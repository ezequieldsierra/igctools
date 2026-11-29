"""Currency routing regression cases. Run with bench run-tests --module igctools.accounts.test_supplier_currency."""

import unittest
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe

from igctools.accounts import supplier_currency as routing


class TestSupplierCurrency(unittest.TestCase):
	def setUp(self):
		permissions = patch.object(routing, "can_select_account", return_value=True)
		self.allowed = permissions.start()
		self.addCleanup(permissions.stop)

	def invoice(self, **fields):
		invoice = frappe._dict(
			doctype="Purchase Invoice",
			supplier="Supplier A",
			company="Company A",
			currency="DOP",
			credit_to="USD payable",
		)
		invoice.update(fields)
		return invoice

	@patch.object(routing, "configured_accounts", return_value={})
	def test_unconfigured_supplier_keeps_native_account(self, _accounts):
		invoice = self.invoice()
		routing.apply_invoice_account(invoice)
		self.assertEqual(invoice.credit_to, "USD payable")

	@patch.object(routing, "check_account")
	@patch.object(routing, "configured_accounts", return_value={"DOP": "DOP payable", "USD": "USD payable"})
	def test_mapping_uses_document_currency(self, _accounts, check):
		invoice = self.invoice()
		routing.apply_invoice_account(invoice, "after_mapping", Mock())
		self.assertEqual((invoice.credit_to, invoice.party_account_currency), ("DOP payable", "DOP"))
		check.assert_called_once_with("DOP payable", "Company A", "DOP")

	@patch.object(routing, "check_account")
	@patch.object(routing, "configured_accounts", return_value={"DOP": "DOP payable", "USD": "USD payable"})
	def test_return_uses_original_ledger(self, _accounts, _check):
		original = frappe._dict(
			company="Company A", supplier="Supplier A", credit_to="DOP payable", party_account_currency="DOP"
		)
		with patch.object(frappe.db, "get_value", return_value=original):
			invoice = self.invoice(currency="USD", is_return=1, return_against="PI-1")
			routing.apply_invoice_account(invoice)
			self.assertEqual((invoice.credit_to, invoice.party_account_currency), ("DOP payable", "DOP"))

	@unittest.skipUnless(find_spec("erpnext"), "Requires ERPNext's invoice currency validator")
	@patch.object(routing, "check_account")
	@patch.object(routing, "configured_accounts", return_value={"DOP": "DOP payable", "USD": "USD payable"})
	def test_invoice_controller_is_preserved_and_currency_check_is_instance_scoped(self, accounts, _check):
		from erpnext.controllers.accounts_controller import AccountsController

		class FiscalInvoice(SimpleNamespace):
			validate_currency = AccountsController.validate_currency

			def get(self, name):
				return getattr(self, name, None)

			def validate(self):
				self.validate_currency()
				self.fiscal_checked = True

		doc = FiscalInvoice(**self.invoice())
		other = FiscalInvoice(**self.invoice())
		routing.apply_invoice_account(doc, "before_validate")
		doc.validate()
		self.assertTrue(doc.fiscal_checked)
		self.assertIs(other.validate_currency.__func__, AccountsController.validate_currency)
		self.assertIs(doc.validate_currency.__func__, routing.validate_invoice_currency)
		doc.credit_to = "USD payable"
		with self.assertRaises(frappe.ValidationError):
			doc.validate()
		accounts.return_value = {}
		with patch.object(AccountsController, "validate_currency") as native:
			doc.validate_currency()
			native.assert_called_once_with(doc)

	@unittest.skipUnless(find_spec("erpnext"), "Requires ERPNext's invoice currency validator")
	@patch.object(routing, "check_account")
	@patch.object(routing, "configured_accounts", return_value={"DOP": "DOP payable"})
	def test_preserves_an_additional_fiscal_currency_check(self, _accounts, _check):
		class FiscalInvoice(SimpleNamespace):
			def get(self, name):
				return getattr(self, name, None)

			def validate_currency(self):
				raise ValueError("Fiscal currency validation")

		doc = FiscalInvoice(**self.invoice())
		routing.apply_invoice_account(doc, "before_validate")
		with self.assertRaisesRegex(ValueError, "Fiscal currency validation"):
			doc.validate_currency()
