"""Supplier-specific payable ledgers. The Supplier's standard account remains its default."""

from types import MethodType

import frappe
from frappe import _
from frappe.utils import cint

ENABLED = "custom_igc_payable_by_currency"
TABLE = "custom_igc_currency_accounts"


def install_fields():
	if "erpnext" not in frappe.get_installed_apps():
		return
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	create_custom_fields(
		{
			"Supplier": [
				{
					"fieldname": ENABLED,
					"label": "Cuenta por pagar según moneda de la factura",
					"fieldtype": "Check",
					"insert_after": "accounts",
					"default": "0",
				},
				{
					"fieldname": TABLE,
					"label": "Cuentas por pagar por moneda",
					"fieldtype": "Table",
					"options": "IGC Supplier Payable Account",
					"insert_after": ENABLED,
					"depends_on": f"eval:doc.{ENABLED}",
				},
			]
		}
	)


def configured_accounts(supplier, company):
	if not (supplier and company):
		return {}
	doc = frappe.get_cached_doc("Supplier", supplier)
	if not cint(doc.get(ENABLED)):
		return {}
	return {row.currency: row.account for row in doc.get(TABLE) or [] if row.company == company}


def check_account(account, company, currency):
	info = frappe.get_cached_value(
		"Account",
		account,
		["company", "account_currency", "account_type", "is_group", "disabled"],
		as_dict=True,
	)
	if (
		not info
		or info.company != company
		or info.account_currency != currency
		or (info.account_type != "Payable" or info.is_group or info.disabled)
	):
		frappe.throw(
			_("La cuenta {0} debe ser una cuenta por pagar activa de {1} en {2}.").format(
				account, company, currency
			)
		)


def can_select_account(account):
	permission = "select" if frappe.only_has_select_perm("Account") else "read"
	return frappe.has_permission("Account", permission, doc=account)


def transaction_account(doc):
	if not doc.get("currency"):
		return
	accounts = configured_accounts(doc.get("supplier"), doc.get("company"))
	if not accounts:
		return
	if doc.doctype == "Purchase Invoice" and doc.get("is_return") and doc.get("return_against"):
		original = frappe.db.get_value(
			"Purchase Invoice",
			{
				"name": doc.return_against,
				"docstatus": 1,
				"supplier": doc.supplier,
				"company": doc.company,
				"currency": doc.currency,
			},
			["credit_to", "party_account_currency"],
			as_dict=True,
		)
		if original and accounts.get(original.party_account_currency) == original.credit_to:
			check_account(original.credit_to, doc.company, original.party_account_currency)
			return original.credit_to, original.party_account_currency
	if doc.currency not in accounts:
		frappe.throw(
			_("Configure una cuenta por pagar en {0} para {1} en {2}.").format(
				doc.currency, doc.supplier, doc.company
			)
		)
	account = accounts[doc.currency]
	check_account(account, doc.company, doc.currency)
	return account, doc.currency


def apply_invoice_account(doc, method=None, *args):
	payable = transaction_account(doc)
	if payable:
		if not can_select_account(payable[0]):
			frappe.throw(
				_("User don't have permissions to select/read this account."), frappe.PermissionError
			)
		doc.credit_to, doc.party_account_currency = payable
		if method == "before_validate":
			from erpnext.controllers.accounts_controller import AccountsController

			# Frappe v15 selects a single invoice controller. Fiscal apps may own
			# that controller while inheriting ERPNext's single-ledger check.
			# Bind only on this invoice, leaving the fiscal controller and its hooks in place.
			if getattr(doc.validate_currency, "__func__", None) is AccountsController.validate_currency:
				doc.validate_currency = MethodType(validate_invoice_currency, doc)


def validate_invoice_currency(doc):
	payable = transaction_account(doc)
	if not payable:
		from erpnext.controllers.accounts_controller import AccountsController

		return AccountsController.validate_currency(doc)
	if (doc.credit_to, doc.party_account_currency) != payable:
		frappe.throw(_("La factura debe usar la cuenta por pagar {0} en {1}.").format(*payable))


@frappe.whitelist()
def invoice_accounts(supplier: str, company: str):
	for dt, name in (("Supplier", supplier), ("Company", company)):
		if not (frappe.has_permission(dt, "select", doc=name) or frappe.has_permission(dt, "read", doc=name)):
			frappe.throw(_("Not permitted"), frappe.PermissionError)
	if not (
		frappe.has_permission("Purchase Invoice", "create")
		or frappe.has_permission("Purchase Invoice", "write")
	):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	return {
		currency: account
		for currency, account in configured_accounts(supplier, company).items()
		if can_select_account(account)
	}


def validate_settings(doc, method=None):
	old = doc.get_doc_before_save()
	enabled = cint(doc.get(ENABLED))
	was_enabled = old and cint(old.get(ENABLED))
	if not (enabled or was_enabled):
		return
	rows = doc.get(TABLE) or []
	if enabled and not rows:
		frappe.throw(_("Agregue al menos una cuenta por pagar por moneda."))
	configured = {}
	if enabled:
		for row in rows:
			key = (row.company, row.currency)
			if key in configured:
				frappe.throw(_("La moneda {0} está repetida para {1}.").format(row.currency, row.company))
			check_account(row.account, row.company, row.currency)
			configured[key] = row.account

	companies = {company for company, currency in configured}
	if was_enabled:
		companies.update(row.company for row in old.get(TABLE) or [])
	defaults = {row.company: row.account for row in doc.get("accounts") or [] if row.account}
	for company in companies:
		primary = defaults.get(company)
		if not primary:
			from erpnext.accounts.party import get_party_account

			primary = get_party_account("Supplier", None if doc.is_new() else doc.name, company)
		currency = frappe.get_cached_value("Account", primary, "account_currency") if primary else None
		mapping = {cur: acc for (co, cur), acc in configured.items() if co == company}
		if mapping and mapping.get(currency) != primary:
			frappe.throw(
				_("Incluya la cuenta predeterminada {0} en las cuentas por moneda de {1}.").format(
					primary, company
				)
			)
		if doc.is_new():
			continue
		# Every posted payable, including unapplied payments, must remain reversible.
		from erpnext.accounts.party import get_party_advance_account

		advance = get_party_advance_account("Supplier", doc.name, company)
		used = frappe.get_all(
			"GL Entry",
			filters={"company": company, "party_type": "Supplier", "party": doc.name, "is_cancelled": 0},
			fields=["account", "account_currency"],
			distinct=True,
		)
		for entry in used:
			if (
				entry.account == advance
				or frappe.get_cached_value("Account", entry.account, "account_type") != "Payable"
			):
				continue
			if (mapping or {currency: primary}).get(entry.account_currency) != entry.account:
				frappe.throw(
					_("Hay movimientos contabilizados en {0}. Conserve esa cuenta para {1}.").format(
						entry.account, entry.account_currency
					)
				)
