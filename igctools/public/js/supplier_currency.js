frappe.ui.form.on("Supplier", {
	setup(frm) {
		frm.set_query("account", "custom_igc_currency_accounts", (_doc, cdt, cdn) => {
			const row = locals[cdt][cdn];
			return {
				filters: {
					company: row.company,
					account_currency: row.currency,
					account_type: "Payable",
					is_group: 0,
					disabled: 0,
				},
			};
		});
	},
});
