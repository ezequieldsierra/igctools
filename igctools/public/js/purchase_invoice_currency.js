(() => {
	async function setPayable(frm) {
		const { supplier, company, currency, docstatus } = frm.doc;
		if (
			docstatus ||
			!supplier ||
			!company ||
			!currency ||
			(frm.doc.is_return && frm.doc.return_against)
		)
			return;
		if (!(frm.perm[0]?.write || frm.perm[0]?.create)) return;
		const key = JSON.stringify([supplier, company]);
		if (frm.__igcPayables?.key !== key) {
			const promise = frappe.xcall("igctools.accounts.supplier_currency.invoice_accounts", {
				supplier,
				company,
			});
			frm.__igcPayables = { key, promise };
		}
		const lookup = frm.__igcPayables;
		let accounts;
		try {
			accounts = await lookup.promise;
		} catch (error) {
			if (frm.__igcPayables === lookup) delete frm.__igcPayables;
			throw error;
		}
		if (
			frm.doc.docstatus ||
			frm.doc.supplier !== supplier ||
			frm.doc.company !== company ||
			frm.doc.currency !== currency
		)
			return;
		const account = accounts?.[currency];
		if (account && frm.doc.credit_to !== account) await frm.set_value("credit_to", account);
	}
	frappe.ui.form.on("Purchase Invoice", {
		refresh: setPayable,
		supplier: setPayable,
		company: setPayable,
		currency: setPayable,
		credit_to: setPayable,
	});
})();
