const get = id => document.getElementById(id);
let token = "";
let account = null;
let revision = null;
let session = 0;

async function api(path, options = {}) {
    const response = await fetch("/api" + path, {
        ...options,
        headers: { Authorization: "Bearer " + token, ...options.headers },
        cache: "no-store",
    });
    if (!response.ok) {
        const payload = await response.json().catch(() => ({}));
        throw new Error(typeof payload.detail === "string" ? payload.detail : "The request could not be completed.");
    }
    return response;
}

function status(message) {
    get("status").textContent = message;
}

async function action(button, handler) {
    const currentSession = session;
    button.disabled = true;
    status("");
    try {
        await handler();
    } catch (error) {
        if (session === currentSession) status(error.message);
    } finally {
        button.disabled = false;
    }
}

function button(label, handler) {
    const node = document.createElement("button");
    node.type = "button";
    node.className = "secondary";
    node.textContent = label;
    node.addEventListener("click", () => action(node, handler));
    return node;
}

async function download(id, version, name) {
    const response = await api("/documents/" + id + "/source?version=" + version);
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function showAnswer(result) {
    const answer = document.createElement("p");
    answer.textContent = result.answer;
    const citations = document.createElement("ul");
    for (const citation of result.citations) {
        const reference = document.createElement("li");
        const parts = [citation.source, "v" + citation.version, citation.section,
            citation.page ? "page " + citation.page : "passage " + citation.position].filter(Boolean);
        reference.append(button(parts.join(" · "), () => download(citation.document, citation.version, citation.source)));
        citations.append(reference);
    }
    const feedback = document.createElement("div");
    feedback.className = "actions";
    for (const [label, helpful] of [["Helpful", true], ["Unhelpful", false]]) {
        feedback.append(button(label, async () => {
            await api("/history/" + result.id + "/feedback", {
                method: "PUT", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ helpful }),
            });
            status("Feedback saved.");
        }));
    }
    get("answer").replaceChildren(answer, citations, feedback);
}

function edit(doc) {
    revision = doc;
    get("file").value = "";
    get("file").required = !doc || account.role !== "admin";
    get("category").value = doc ? doc.category : "general";
    get("scope").value = doc ? doc.scope : "all";
    get("scope").disabled = !!doc && account.role === "editor";
    get("cancel-edit").hidden = !doc;
    get("upload-title").textContent = doc ? "Update " + doc.filename : "Upload a document";
    get("upload-submit").textContent = doc ? "Save update" : "Upload";
}

async function refresh() {
    const currentSession = session;
    const results = await Promise.all([api("/documents"), api("/history")]);
    const [documents, history] = await Promise.all(results.map(response => response.json()));
    if (session !== currentSession) return;
    get("documents").replaceChildren();
    get("history").replaceChildren();
    const currentFilter = get("filter").value;
    get("filter").replaceChildren(new Option("All categories", ""));
    for (const category of new Set(documents.map(doc => doc.category))) {
        get("filter").add(new Option(category, category));
    }
    get("filter").value = [...get("filter").options].some(option => option.value === currentFilter) ? currentFilter : "";
    if (!documents.length) {
        const empty = document.createElement("li");
        empty.textContent = "No documents are available to this account.";
        get("documents").append(empty);
    }
    for (const doc of documents) {
        const row = document.createElement("li");
        row.textContent = doc.filename + " · v" + doc.version + " · " + doc.category + " · " + doc.chunks + " passages";
        if (account.role !== "reader") row.textContent += " · " + doc.scope;
        const actions = document.createElement("div");
        actions.className = "actions";
        actions.append(button("Download", () => download(doc.id, doc.version, doc.filename)));
        if (account.role !== "reader") {
            actions.append(button("Update", async () => { edit(doc); get("file").focus(); }));
            actions.append(button("Re-index", async () => {
                await api("/documents/" + doc.id + "/reindex?expected=" + doc.version, { method: "POST" });
                await refresh();
                status("Document re-indexed.");
            }));
        }
        if (account.role === "admin") {
            actions.append(button("Delete", async () => {
                if (!window.confirm("Delete all versions of " + doc.filename + "?")) return;
                await api("/documents/" + doc.id + "?expected=" + doc.version, { method: "DELETE" });
                get("answer").replaceChildren();
                await refresh();
                status("Document deleted.");
            }));
        }
        row.append(actions);
        get("documents").append(row);
    }
    for (const result of history) {
        const row = document.createElement("li");
        row.append(button(result.answer.slice(0, 100), async () => showAnswer(result)));
        get("history").append(row);
    }
}

get("login-form").addEventListener("submit", event => {
    event.preventDefault();
    action(event.submitter, async () => {
        token = get("token").value.trim();
        try {
            account = await (await api("/me")).json();
            await refresh();
        } catch (error) {
            token = "";
            account = null;
            throw error;
        }
        get("token").value = "";
        get("login").hidden = true;
        get("workspace").hidden = false;
        get("workspace-title").textContent = account.tenant;
        get("upload-form").hidden = account.role === "reader";
        get("admin").hidden = account.role !== "admin";
        get("scope").options[2].hidden = account.role !== "admin";
        edit(null);
        get("question").focus();
    });
});

get("signout").addEventListener("click", () => {
    session += 1;
    token = "";
    account = null;
    revision = null;
    for (const id of ["documents", "answer", "history", "admin-output"]) get(id).replaceChildren();
    get("ask-form").reset();
    get("upload-form").reset();
    get("workspace").hidden = true;
    get("login").hidden = false;
    status("");
    get("token").focus();
});

get("ask-form").addEventListener("submit", event => {
    event.preventDefault();
    const currentSession = session;
    action(event.submitter, async () => {
        status("Searching your documents…");
        const result = await (await api("/ask", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ question: get("question").value, category: get("filter").value || null }),
        })).json();
        if (session !== currentSession) return;
        showAnswer(result);
        status(result.status === "answered" ? "Answer ready." : "Check the response for next steps.");
        await refresh();
    });
});

get("cancel-edit").addEventListener("click", () => edit(null));
get("upload-form").addEventListener("submit", event => {
    event.preventDefault();
    const currentSession = session;
    action(event.submitter, async () => {
        const file = get("file").files[0];
        const query = new URLSearchParams({ category: get("category").value, scope: get("scope").value });
        if (revision) query.set("expected", revision.version);
        let path = "/documents" + (revision ? "/" + revision.id : "");
        let method = revision ? "PUT" : "POST";
        if (file) query.set("filename", file.name);
        else { path += "/metadata"; method = "PATCH"; }
        const options = file ? { method, body: file, headers: { "Content-Type": "application/octet-stream" } } : { method };
        const result = await (await api(path + "?" + query, options)).json();
        if (session !== currentSession) return;
        edit(null);
        get("answer").replaceChildren();
        await refresh();
        status(result.duplicate ? "These bytes are already indexed under this access scope." : "Document indexed.");
    });
});

for (const [id, path] of [["audit", "/admin/events"], ["evaluation", "/admin/evaluation"]]) {
    const node = get(id);
    node.addEventListener("click", () => {
        const currentSession = session;
        action(node, async () => {
            const report = await (await api(path)).json();
            if (session !== currentSession) return;
            get("admin-output").textContent = JSON.stringify(report.retrieval || report, null, 2);
        });
    });
}
