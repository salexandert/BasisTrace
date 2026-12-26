(() => {
    const get = id => document.getElementById(id);
    const panel = get("folder-review"), choose = get("choose-folder"), picker = get("folder-picker");
    const confirm = get("folder-confirm"), cancel = get("folder-cancel"), recursive = get("folder-recursive");
    const status = get("folder-status"), list = get("folder-files"), saved = get("folder-saved");
    const scopeBox = get("folder-scope"), exceptionsWrap = get("folder-exceptions-wrap"), exceptionsList = get("folder-exceptions");
    const rollbackForm = get("folder-rollback-form"), rollbackInput = get("folder-rollback-revision"), rollbackBtn = get("folder-rollback-button");
    const addAnotherFolderBtn = get("folder-add-another");
    let entries = [], pending;
    if (!picker || !("webkitdirectory" in picker)) {
        if (choose) choose.hidden = true;
        return;
    }
    const sourceNames = {
        coinbase_raw: "Coinbase",
        ledger_live: "Ledger Live",
        gdax: "GDAX",
        cashapp: "Cash App",
        coinbase: "Coinbase"
    };
    const rootFolder = path => {
        const parts = String(path || "").split("/");
        return parts.length > 1 ? parts[0] : "(selected folder)";
    };
    const isReadyWithToken = result => result?.status === "Ready" && Boolean(result?.token);
    const selected = () => entries.filter(e => isReadyWithToken(e.review) && e.checked);
    const setPreviousLabel = visible => {
        const prev = get("previous-receipt-label");
        if (prev) prev.hidden = !visible;
    };
    function renderScope(locked = false) {
        if (!scopeBox) return;
        const roots = Array.from(new Set(entries.map(e => rootFolder(e.path))));
        scopeBox.replaceChildren();
        if (!roots.length) {
            scopeBox.hidden = true;
            return;
        }
        scopeBox.hidden = false;
        const title = document.createElement("strong");
        title.textContent = "Selected folders in scope: ";
        scopeBox.append(title);
        roots.forEach(folder => {
            const chip = document.createElement("span");
            chip.className = "badge badge-light border mr-2 mb-1";
            chip.textContent = folder + " ";
            if (!locked) {
                const remove = document.createElement("button");
                remove.type = "button";
                remove.className = "btn btn-link btn-sm p-0 ml-1";
                remove.setAttribute("aria-label", "Remove folder " + folder);
                remove.textContent = "Remove";
                remove.onclick = () => {
                    entries = entries.filter(e => rootFolder(e.path) !== folder);
                    if (!entries.length) {
                        cancel.click();
                    } else {
                        review(false);
                    }
                };
                chip.append(remove);
            }
            scopeBox.append(chip);
        });
    }
    function counts() {
        const ready = selected();
        const n = ready.length;
        const total = key => ready.reduce((sum, e) => sum + (e.review?.[key] || 0), 0);
        const exceptions = entries.filter(e => !isReadyWithToken(e.review));
        confirm.disabled = !n;
        confirm.textContent = "Import selected ready files (" + n + ")";
        const outgoing = total("outgoing");
        const incoming = total("incoming");
        const movementPart = (outgoing + incoming)
            ? " Estimated movement checks: " + outgoing + " outgoing and " + incoming +
              " incoming to check against other files. A movement is not automatically a taxable event."
            : "";
        const mappingPart = entries.some(e => e.review?.status === "Needs mapping")
            ? " Files needing column mapping stay separate for individual review."
            : "";
        status.textContent = "Awaiting confirmation: " + n + " of " + entries.length + " files selected. " +
            total("rows") + " transaction rows recognized, 0 parsing problems. Nothing saved yet." +
            movementPart +
            (exceptions.length ? " " + exceptions.length + " file(s) excluded or separated for individual review." : "") +
            mappingPart;
    }
    function buildRow(e, locked) {
        const row = document.createElement("li"), label = document.createElement("label");
        const result = e.review;
        if (!locked && isReadyWithToken(result)) {
            const box = document.createElement("input");
            box.type = "checkbox";
            box.checked = e.checked;
            box.onchange = () => { e.checked = box.checked; counts(); };
            label.append(box, " ");
        }
        const parts = [
            e.path,
            sourceNames[result?.source] || result?.source,
            result?.coverage,
            result?.source_rows ? result.source_rows + " source rows, " + result.rows + " transactions" : "",
            result?.fiat_excluded ? result.fiat_excluded + " fiat-only rows excluded" : "",
            result?.outgoing ? result.outgoing + " outgoing" : "",
            result?.incoming ? result.incoming + " incoming" : "",
            result?.status || "Checking"
        ];
        if (result?.reason) parts.push(result.reason);
        label.append(parts.filter(Boolean).join(" / "));
        row.append(label);
        if (result?.retained_name) {
            const receipt = document.createElement("details");
            const title = document.createElement("summary");
            title.textContent = "Saved source filename";
            receipt.append(title, result.retained_name);
            row.append(receipt);
        }
        return row;
    }
    function render(locked = false) {
        renderScope(locked);
        list.replaceChildren();
        if (exceptionsList) exceptionsList.replaceChildren();
        const readyItems = entries.filter(e => isReadyWithToken(e.review) || e.review?.status === "Saved" || !e.review);
        const exceptionItems = entries.filter(e => e.review && !isReadyWithToken(e.review) && e.review.status !== "Saved");
        readyItems.forEach(e => list.append(buildRow(e, locked)));
        if (exceptionsList && exceptionsWrap) {
            exceptionItems.forEach(e => exceptionsList.append(buildRow(e, true)));
            exceptionsWrap.hidden = exceptionItems.length === 0;
        } else {
            exceptionItems.forEach(e => list.append(buildRow(e, true)));
        }
    }
    function exclusionBreakdown(batchSet) {
        const reasons = {};
        entries.forEach(e => {
            if (batchSet.has(e)) return;
            const key = e.review?.status || "Excluded";
            reasons[key] = (reasons[key] || 0) + 1;
        });
        return Object.entries(reasons).map(([reason, count]) => count + " " + reason).join("; ");
    }
    async function review(saving) {
        const data = new FormData();
        const previewableExt = /\.(csv|xlsx|xls|pdf|jpg|jpeg|png)$/i;
        const batch = saving ? selected() : entries.filter(e => {
            e.review = null;
            if (!recursive.checked && e.path.split("/").length > 2) e.review = {status: "Subfolder excluded"};
            else if (/\.(zip|tar|gz|7z|rar)$/i.test(e.file.name)) e.review = {status: "Archive not unpacked, not uploaded"};
            else if (/\.(doc|docx|txt)$/i.test(e.file.name)) e.review = {status: "Document (use Tax Evidence if a tax return/summary), not uploaded"};
            else if (!previewableExt.test(e.file.name)) e.review = {status: "Unsupported file type, not uploaded"};
            return !e.review;
        });
        if (!batch.length) {
            render();
            counts();
            return;
        }
        batch.forEach(e => {
            data.append("files", e.file, e.file.name);
            if (saving) data.append("token", e.review.token);
        });
        const controller = new AbortController();
        pending = controller;
        cancel.disabled = saving;
        choose.disabled = recursive.disabled = confirm.disabled = true;
        setPreviousLabel(true);
        status.textContent = (saving ? "Saving " : "Reading ") + batch.length + (saving ? " CSV file(s)" : " file(s)") + " locally...";
        render(true);
        try {
            const response = await fetch(panel.dataset.url, {method: "POST", body: data, signal: controller.signal});
            if (pending !== controller) return;
            if (response.status === 413) throw new Error("Folder too large. Choose smaller subfolders.");
            const result = await response.json();
            if (pending !== controller) return;
            if (!response.ok) throw new Error(result.error || "Check the source files.");
            batch.forEach((e, i) => { e.review = result.files[i]; });
            if (saving) {
                const batchSet = new Set(batch);
                batch.forEach(e => { e.review.status = "Saved"; });
                entries.forEach(e => { if (e.review?.token) e.review.status = "Excluded by choice"; });
                setPreviousLabel(false);
                const excludedCount = entries.length - batch.length;
                const reasonsText = excludedCount ? " (" + exclusionBreakdown(batchSet) + ")" : "";
                const outgoing = result.outgoing_count || 0;
                const incoming = result.incoming_count || 0;
                const movementNote = (outgoing + incoming)
                    ? " Estimated movement checks: " + outgoing + " outgoing and " + incoming + " incoming."
                    : "";
                status.textContent = "Saved " + result.imported_count + " transactions (0 parsing problems) from " + batch.length +
                    " file(s) in revision " + result.revision + ". Previous revision: " + (result.previous_revision ?? "none") +
                    ". Files excluded: " + excludedCount + reasonsText + "." + movementNote;
                if (rollbackForm && rollbackInput && rollbackBtn) {
                    if (result.previous_revision !== null && result.previous_revision !== undefined) {
                        rollbackInput.value = result.previous_revision;
                        rollbackBtn.textContent = "Return to revision " + result.previous_revision;
                        rollbackForm.hidden = false;
                    } else {
                        rollbackForm.hidden = true;
                    }
                }
                if (result.data_summary) {
                    if (typeof window.gainzUpdateSourceReceipt === "function") {
                        window.gainzUpdateSourceReceipt(result.data_summary);
                    }
                    if (typeof window.gainzUpdateImportReceipts === "function") {
                        window.gainzUpdateImportReceipts(result.data_summary);
                    }
                    if (typeof window.gainzRenderDataSources === "function") {
                        window.gainzRenderDataSources(result.data_summary);
                    }
                    if (result.data_summary.support_preview) {
                        const previewEl = get("support-preview");
                        if (previewEl) previewEl.textContent = result.data_summary.support_preview;
                    }
                }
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
            status.textContent = err.message + (saving ? " You can retry safely without duplicating rows, or cancel to review." : " No transactions saved.");
            if (saving && selected().length) {
                confirm.disabled = false;
                confirm.textContent = "Retry selected files (" + selected().length + ")";
            } else {
                confirm.disabled = true;
            }
        } finally {
            if (pending === controller) {
                pending = null;
                choose.disabled = cancel.disabled = false;
                recursive.disabled = !saved.hidden;
            }
        }
    }
    choose.onclick = () => picker.click();
    if (addAnotherFolderBtn) {
        addAnotherFolderBtn.onclick = () => picker.click();
    }
    picker.onchange = () => {
        if (!picker.files.length) return;
        if (!saved.hidden) entries = [];
        const existingPaths = new Set(entries.map(e => e.path));
        Array.from(picker.files).forEach(file => {
            const rel = file.webkitRelativePath || file.name;
            if (!existingPaths.has(rel)) {
                entries.push({file, path: rel, checked: true});
                existingPaths.add(rel);
            }
        });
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
        if (exceptionsList) exceptionsList.replaceChildren();
        if (exceptionsWrap) exceptionsWrap.hidden = true;
        if (scopeBox) { scopeBox.replaceChildren(); scopeBox.hidden = true; }
        panel.hidden = true;
        setPreviousLabel(false);
        choose.textContent = "Choose folder";
        choose.disabled = get("upload_csv_form").hidden = get("upload_exchange_csv").parentElement.hidden = false;
        get("import_selected_file_status").hidden = false;
        const returnLink = document.querySelector("#add-source-return a");
        if (returnLink && !returnLink.closest("#add-source-return")?.hidden) {
            returnLink.focus();
        } else {
            choose.focus();
        }
    };
})();
