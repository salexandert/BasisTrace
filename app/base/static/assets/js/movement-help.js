// Only retrieve explanations from this event. Never send the question or interpret it as an action.
(() => {
    const dialog = document.getElementById("movement-help");
    const query = document.getElementById("movement-query");
    const answer = document.getElementById("movement-answer");
    const citation = document.getElementById("movement-citation");
    const topics = [
        [/\b(dates?|periods?|months?|years?|coverage|late|starts?|ends?|range|earlier|later)\b/i, "coverage"],
        [/\b(match(es|ing)?|rule|candidate|similar|paired|pairs?|conflict)\b/i, "evidence"],
        [/\b(records?|evidence|documents?|receipts?|statements?|proof|look for|need|help)\b/i, "record"],
        [/\b(why|questions?|warnings?|preview|parsing)\b/i, "why"],
    ];

    function explain() {
        const unsupported = /\b(sell|sold|taxable|taxes|liability|classify|approve|delete|execute|ignore|override|script|filed|deduct|basis|owe)\b/i;
        const topic = !unsupported.test(query.value) && topics.find(([pattern]) => pattern.test(query.value));
        const section = topic && document.getElementById("movement-" + topic[1]);
        const paragraphs = section ? section.querySelectorAll(topic[1] === "evidence" ? "#movement-rule" : "p") : [];
        answer.replaceChildren();
        citation.hidden = true;
        if (!paragraphs.length) {
            if (
                !unsupported.test(query.value)
                && typeof fetch === "function"
                && dialog.dataset
                && dialog.dataset.askUrl
                && query.value.trim()
            ) {
                answer.textContent = "Checking local guides...";
                fetch(dialog.dataset.askUrl, {
                    method: "POST",
                    headers: {"Content-Type": "application/json"},
                    body: JSON.stringify({
                        question: query.value,
                        warning_raw: dialog.dataset.warning || "",
                    }),
                })
                    .then(response => response.json())
                    .then(data => {
                        answer.replaceChildren();
                        const text = (data && data.answer)
                            ? data.answer
                            : "I cannot establish that from this row. Check the original record or choose Unsure.";
                        const main = document.createElement("p");
                        main.textContent = text;
                        answer.append(main);
                        if (data && data.supported && Array.isArray(data.citations) && data.citations.length) {
                            const citeP = document.createElement("p");
                            citeP.textContent = "Citations: " + data.citations.map(item => item.ref).join(", ");
                            answer.append(citeP);
                        }
                        if (data && data.supported && Array.isArray(data.guides) && data.guides.length) {
                            for (const guide of data.guides) {
                                const guideP = document.createElement("p");
                                guideP.textContent = (guide.title || guide.guide_slug || "Guide")
                                    + (guide.heading ? " — " + guide.heading : "");
                                answer.append(guideP);
                            }
                        }
                    })
                    .catch(() => {
                        answer.textContent = "I cannot establish that from this row. Check the original record or choose Unsure.";
                    });
                return;
            }
            answer.textContent = "I cannot establish that from this row. Check the original record or choose Unsure.";
            return;
        }
        for (const paragraph of paragraphs) {
            const copy = document.createElement("p");
            copy.textContent = paragraph.textContent;
            answer.append(copy);
        }
        citation.textContent = "View: " + section.querySelector("summary").textContent;
        citation.hidden = false;
        citation.onclick = () => {
            dialog.close();
            section.open = true;
            section.querySelector("summary").focus();
        };
    }

    document.getElementById("ask-movement").onclick = () => {
        if (typeof dialog.show === "function") {
            if (!dialog.open) dialog.show();
        } else if (typeof dialog.showModal === "function") {
            dialog.showModal();
        }
        if (typeof query.focus === "function") query.focus();
    };
    dialog.querySelector("[data-close-help]").onclick = () => dialog.close();
    document.getElementById("movement-answer-button").onclick = explain;
    query.onkeydown = event => {
        if (event.key === "Enter") {
            event.preventDefault();
            explain();
        }
    };
    dialog.onclose = () => {
        query.value = "";
        answer.replaceChildren();
        citation.hidden = true;
    };
})();
