"""Currency routing regression cases. Run with bench run-tests --module igctools.accounts.test_supplier_currency."""

import unittest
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
