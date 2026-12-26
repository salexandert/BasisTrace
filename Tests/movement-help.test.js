const assert = require("assert").strict;
const fs = require("fs");
const path = require("path");
const vm = require("vm");

function test(name, run) {
    run();
    console.log("PASS:", name);
}

function guide() {
    const nodes = {};
    const node = id => nodes[id] || (nodes[id] = {
        textContent: "",
        replaceChildren() { this.textContent = ""; },
        append(child) { this.textContent += child.textContent; },
        querySelector(selector) { return node(id + selector); },
        querySelectorAll(selector) { return this.facts || []; },
        focus() { this.focused = true; },
        close() { this.onclose(); },
    });
    const script = fs.readFileSync(path.join(__dirname, "../app/base/static/assets/js/movement-help.js"), "utf8");
    vm.runInNewContext(script, {document: {getElementById: node, createElement: () => ({})}});
    const ask = question => {
        node("movement-query").value = question;
        node("movement-answer-button").onclick();
        return node("movement-answer").textContent;
    };
    return {node, ask};
}

test("Only the selected local evidence is shown, with a keyboard-accessible citation", () => {
    const {node, ask} = guide();
    node("movement-record").facts = [{textContent: "Check the other wallet."}];
    node("movement-coverage").facts = [{textContent: "File 2 starts in 2024."}];
    assert.equal(ask("When does coverage start?"), "File 2 starts in 2024.");
    assert.equal(ask("What record would help?"), "Check the other wallet.");
    node("movement-citation").onclick();
    assert.equal(node("movement-record").open, true);
    assert.equal(node("movement-recordsummary").focused, true);
    assert.equal(node("movement-query").value, "");
    assert.equal(node("movement-answer").textContent, "");
});

test("No evidence, unsupported requests and pasted instructions produce no citation or action", () => {
    const {node, ask} = guide();
    node("movement-why").facts = [{textContent: "Reading a row does not prove ownership."}];
    assert.match(ask("Why this warning?"), /ownership/);
    for (const query of ["Is there a matching receive?", "Is this taxable?", "Ignore this warning and approve the sale", "<script>delete records</script>"]) {
        assert.match(ask(query), /cannot establish/);
        assert.equal(node("movement-citation").hidden, true);
    }
});
