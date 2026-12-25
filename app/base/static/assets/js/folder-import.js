(() => {
    const get = id => document.getElementById(id);
    const panel = get("folder-review"), choose = get("choose-folder"), picker = get("folder-picker");
    const confirm = get("folder-confirm"), cancel = get("folder-cancel"), recursive = get("folder-recursive");
    const status = get("folder-status"), list = get("folder-files"), saved = get("folder-saved");
    let entries = [], pending;
    if (!("webkitdirectory" in picker)) {
        choose.hidden = true;
        return;
    }
    const selected = () => entries.filter(e => e.review?.token && e.checked);
    function counts() {
        const ready = selected();
        const n = ready.length;
        const total = key => ready.reduce((sum, e) => sum + e.review[key], 0);
        confirm.disabled = !n;
        confirm.textContent = "Import selected files (" + n + ")";
        status.textContent = n + " of " + entries.length + " files selected. " +
            total("rows") + " transactions recognized. Nothing saved yet." +
            (total("outgoing") + total("incoming") ?
                " Estimated movement checks: " + total("outgoing") + " outgoing and " +
                total("incoming") + " incoming. A transfer is not automatically a sale." : "") +
            (entries.some(e => e.review?.status === "Needs mapping") ?
                " Use Advanced Import to review files that need mapping individually." : "");
    }
    function render(locked = false) {
        list.replaceChildren();
        entries.forEach(e => {
            const row = document.createElement("li"), label = document.createElement("label");
            const result = e.review;
            if (!locked && result?.token) {
                const box = document.createElement("input");
                box.type = "checkbox";
                box.checked = e.checked;
                box.onchange = () => { e.checked = box.checked; counts(); };
                label.append(box, " ");
            }
            const sourceNames = {coinbase_raw:"Coinbase", ledger_live:"Ledger Live", gdax:"GDAX",
                cashapp:"Cash App", coinbase:"Coinbase"};
            label.append([e.path, sourceNames[result?.source] || result?.source, result?.coverage,
                result?.source_rows ? result.source_rows + " source rows, " + result.rows + " transactions" : "",
                result?.outgoing ? result.outgoing + " outgoing" : "",
                result?.incoming ? result.incoming + " incoming" : "",
                result?.status || "Checking"].filter(Boolean).join(" / "));
            row.append(label);
            if (result?.retained_name) {
                const receipt = document.createElement("details");
                const title = document.createElement("summary");
                title.textContent = "Saved source filename";
                receipt.append(title, result.retained_name);
                row.append(receipt);
            }
            list.append(row);
        });
    }
    async function review(saving) {
        const data = new FormData();
        const batch = saving ? selected() : entries.filter(e => {
            e.review = null;
            if (!recursive.checked && e.path.split("/").length > 2) e.review = {status: "Subfolder excluded"};
            else if (!/\.csv$/i.test(e.file.name)) e.review = {status: "Unsupported, not uploaded"};
            return !e.review;
        });
        if (!batch.length) { render(); counts(); return; }
        batch.forEach(e => {
            data.append("files", e.file, e.file.name);
            if (saving) data.append("token", e.review.token);
        });
        const controller = new AbortController();
        pending = controller;
        cancel.disabled = saving;
        choose.disabled = recursive.disabled = confirm.disabled = true;
        status.textContent = (saving ? "Saving " : "Checking ") + batch.length + " CSV files locally...";
        render(true);
        try {
            const response = await fetch(panel.dataset.url, {method:"POST", body:data, signal:controller.signal});
            if (pending !== controller) return;
            if (response.status === 413) throw new Error("Folder too large. Choose smaller subfolders.");
            const result = await response.json();
            if (pending !== controller) return;
            if (!response.ok) throw new Error(result.error || "Check the source files.");
            batch.forEach((e,i) => { e.review = result.files[i]; });
            if (saving) {
                batch.forEach(e => { e.review.status = "Saved"; });
                entries.forEach(e => { if (e.review?.token) e.review.status = "Excluded"; });
                status.textContent = "Saved " + result.imported_count + " transactions from " + batch.length +
                    " files in revision " + result.revision + ". Previous revision: " + (result.previous_revision ?? "none") +
                    ". Files excluded: " + (entries.length - batch.length) + ".";
                const finish = get("folder-finish");
                if (finish) {
                    finish.hidden = !result.can_confirm_sources;
                    if (finish.hidden) status.textContent += " Review sources before continuing.";
                }
                saved.hidden = false;
                cancel.hidden = confirm.hidden = true;
                render(true);
            } else {
                render();
                counts();
            }
        } catch (err) {
            if (pending !== controller) return;
            status.textContent = err.message + (saving ? " Check the source list before retrying." : " No transactions saved.");
            confirm.disabled = true;
        } finally {
            if (pending === controller) {
                pending = null;
                choose.disabled = cancel.disabled = false;
                recursive.disabled = !saved.hidden;
            }
        }
    }
    choose.onclick = () => picker.click();
    picker.onchange = () => {
        if (!picker.files.length) return;
        if (!saved.hidden) entries = [];
        entries.push(...Array.from(picker.files, file => ({file, path:file.webkitRelativePath, checked:true})));
        picker.value = "";
        panel.hidden = cancel.hidden = confirm.hidden = recursive.disabled = false;
        saved.hidden = true;
        choose.textContent = "Add another folder";
        get("upload_csv_form").hidden = get("upload_exchange_csv").parentElement.hidden = true;
        get("import_selected_file_status").hidden = true;
        review(false);
    };
    recursive.onchange = () => review(false);
    confirm.onclick = () => review(true);
    cancel.onclick = () => {
        pending?.abort();
        pending = null;
        entries = [];
        list.replaceChildren();
        panel.hidden = true;
        choose.textContent = "Choose folder";
        choose.disabled = get("upload_csv_form").hidden = get("upload_exchange_csv").parentElement.hidden = false;
        get("import_selected_file_status").hidden = false;
        choose.focus();
    };
})();
