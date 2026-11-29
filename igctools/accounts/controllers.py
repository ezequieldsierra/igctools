import frappe
from erpnext.accounts.doctype.gl_entry.gl_entry import GLEntry
from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import PurchaseInvoice
from erpnext.accounts.party import (
	get_party_advance_account,
	validate_party_account_rows,
	validate_party_gle_currency,
)
from erpnext.accounts.utils import get_account_currency
from erpnext.buying.doctype.purchase_order.purchase_order import PurchaseOrder
from erpnext.buying.doctype.supplier.supplier import Supplier
from erpnext.buying.doctype.supplier_quotation.supplier_quotation import SupplierQuotation
from erpnext.exceptions import InvalidAccountCurrency
from erpnext.stock.doctype.price_list.price_list import validate_default_price_list_side
from erpnext.stock.doctype.purchase_receipt.purchase_receipt import PurchaseReceipt
from frappe import _
from frappe.utils import cint

from igctools.accounts.supplier_currency import (
	ENABLED,
	TABLE,
	apply_invoice_account,
	check_account,
	configured_accounts,
	transaction_account,
)


class SupplierCurrencyMixin:
	def validate_currency(self):
		if not transaction_account(self):
			return super().validate_currency()


class CurrencyPurchaseOrder(SupplierCurrencyMixin, PurchaseOrder):
	pass


class CurrencyPurchaseReceipt(SupplierCurrencyMixin, PurchaseReceipt):
	pass


class CurrencySupplierQuotation(SupplierCurrencyMixin, SupplierQuotation):
	pass


class CurrencyPurchaseInvoice(SupplierCurrencyMixin, PurchaseInvoice):
	def set_missing_values(self, for_validate=False):
		apply_invoice_account(self)
		return super().set_missing_values(for_validate)


class CurrencyGLEntry(GLEntry):
	def validate_currency(self):
		if self.is_cancelled or self.party_type != "Supplier" or not self.party:
			return super().validate_currency()
		accounts = configured_accounts(self.party, self.company)
		if not accounts:
			return super().validate_currency()

		currency = get_account_currency(self.account)
		account_type = frappe.get_cached_value("Account", self.account, "account_type")
		if self.account not in accounts.values():
			advance = get_party_advance_account("Supplier", self.party, self.company)
			if self.account != advance:
				if account_type != "Payable":
					return super().validate_currency()
				frappe.throw(
					_("La cuenta {0} no está configurada para {1} en {2}.").format(
						self.account, self.party, self.company
					),
					InvalidAccountCurrency,
				)
		else:
			check_account(self.account, self.company, currency)
			if accounts.get(currency) != self.account:
				frappe.throw(
					_("Revise la moneda configurada para la cuenta {0}.").format(self.account),
					InvalidAccountCurrency,
				)
		if not self.account_currency:
			self.account_currency = currency
		if self.account_currency != currency:
			frappe.throw(
				_("La moneda del asiento debe coincidir con la cuenta {0} ({1}).").format(
					self.account, currency
				),
				InvalidAccountCurrency,
			)


class CurrencySupplier(Supplier):
	def validate(self):
		if not cint(self.get(ENABLED)):
			return super().validate()
		# ERPNext v15 validates every default account against one unordered historical
		# GL row. For enrolled companies use the explicit mapping instead. Retain
		# the other Supplier.validate checks, including per-company advance accounts.
		self.flags.is_new_doc = self.is_new()
		if (
			frappe.defaults.get_global_default("supp_master_name") == "Naming Series"
			and not self.naming_series
		):
			frappe.throw(_("Series is mandatory"))
		validate_party_account_rows(self, "Supplier")
		companies = {row.company for row in self.get(TABLE) or []}
		for row in self.get("accounts") or []:
			currency = get_account_currency(row.account)
			if row.company not in companies:
				validate_party_gle_currency("Supplier", self.name, row.company, currency)
			company_currency = frappe.get_cached_value("Company", row.company, "default_currency")
			if (
				self.default_currency
				and currency
				and self.default_currency not in (currency, company_currency)
			):
				frappe.throw(
					_(
						"Billing currency must be equal to either default company's currency or party account currency"
					)
				)
		self.validate_supplier_group()
		validate_default_price_list_side(self.default_price_list, "buying")
		self.validate_internal_supplier()
		self.validate_primary_contact_and_address()
		self.add_role_for_user()
		self.validate_currency_for_receivable_payable_and_advance_account()
