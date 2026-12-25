const { mkdtempSync, readFileSync, rmdirSync, unlinkSync, writeFileSync } = require("node:fs");
const assert = require("node:assert/strict");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { chromium } = require("playwright-core");

async function smoke() {
    const browser = await chromium.launch({
        executablePath: process.env.AVYENTRA_BROWSER, headless: true,
    });
    const temporary = mkdtempSync(join(tmpdir(), "avyentra-browser-"));
    const code = "browser" + Date.now();
    const filename = "browser-verification-" + code + ".md";
    const fixture = join(temporary, filename);
    try {
        const baseUrl = process.env.AVYENTRA_BROWSER_URL || "http://127.0.0.1:8000";
        const page = await browser.newPage({ acceptDownloads: true });
        page.setDefaultTimeout(10_000);
        const errors = [];
        page.on("pageerror", error => errors.push(error.message));
        const login = async tokenFile => {
            await page.getByLabel("Workspace token").fill(readFileSync(tokenFile, "utf8").trim());
            await page.getByRole("button", { name: "Sign in" }).click();
            await page.getByRole("heading", { name: "Documents" }).waitFor();
        };
        await page.goto(baseUrl + "/workspace/");
        await login(process.env.AVYENTRA_BROWSER_ADMIN_TOKEN_FILE);
        const quote = "Visitor badge exchange code " + code + " takes place at the Maple desk.";
        const text = "# Visitor badge exchange\n\n" + quote;
        writeFileSync(fixture, text);
        await page.locator("#upload-form").waitFor();
        await page.locator("#file").setInputFiles(fixture);
        const invalid = await page.locator("#upload-form").evaluate(form => (
            [...form.elements].filter(input => !input.validity.valid)
                .map(input => input.id + ": " + input.validationMessage)
        ));
        assert.deepEqual(invalid, []);
        const [upload] = await Promise.all([
            page.waitForResponse(response => response.request().method() === "POST" && response.url().includes("/api/documents?")),
            page.getByRole("button", { name: "Upload", exact: true }).click(),
        ]);
        assert.ok(upload.ok(), "Upload returned HTTP " + upload.status());
        await page.getByText("Document indexed.", { exact: true }).waitFor();
        const document = page.getByRole("listitem").filter({ hasText: filename });
        await document.waitFor();
        await page.getByLabel("Ask your documents").fill("Where does visitor badge exchange code " + code + " take place?");
        await page.getByRole("button", { name: "Ask", exact: true }).click();
        const answer = page.locator("#answer");
        await answer.getByText(quote, { exact: true }).waitFor();
        const citation = answer.getByRole("button", { name: filename + " · v1 · Visitor badge exchange · passage 1" });
        const [download] = await Promise.all([page.waitForEvent("download"), citation.click()]);
        assert.equal(download.suggestedFilename(), filename);
        assert.equal(readFileSync(await download.path(), "utf8"), text);
        await answer.getByRole("button", { name: "Helpful", exact: true }).click();
        await page.getByText("Feedback saved.", { exact: true }).waitFor();
        await page.getByRole("button", { name: "Activity and ingestion status" }).click();
        await page.waitForFunction(() => document.getElementById("admin-output").textContent.includes("answer.feedback"));
        await page.getByRole("button", { name: "Evaluation results" }).click();
        await page.waitForFunction(() => document.getElementById("admin-output").textContent.includes("recall_at_5"));
        await document.getByRole("button", { name: "Update", exact: true }).click();
        await page.getByLabel("Access", { exact: true }).selectOption("admin");
        await page.getByRole("button", { name: "Save update", exact: true }).click();
        await page.waitForFunction(name => Array.from(document.querySelectorAll("#documents li")).some(
            item => item.textContent.includes(name) && item.textContent.includes(" · admin")
        ), filename);
        await page.getByRole("button", { name: "Sign out" }).click();
        await login(process.env.AVYENTRA_BROWSER_READER_TOKEN_FILE);
        assert.equal(await page.locator("#admin").isVisible(), false);
        assert.equal(await page.locator("#documents").getByText(filename, { exact: false }).count(), 0);
        await page.getByLabel("Ask your documents").fill("What is the policy?");
        await page.getByRole("button", { name: "Ask", exact: true }).click();
        await answer.getByText("Which policy, asset or process do you mean?").waitFor();
        assert.deepEqual(errors, []);
        await page.getByRole("button", { name: "Sign out" }).click();
        await login(process.env.AVYENTRA_BROWSER_ADMIN_TOKEN_FILE);
        page.once("dialog", dialog => dialog.accept());
        await page.getByRole("listitem").filter({ hasText: filename }).getByRole("button", { name: "Delete" }).click();
        await page.getByText("Document deleted.", { exact: true }).waitFor();
        console.log("Browser smoke passed: sign-in, upload, answer, citation download, feedback, audit, evaluation, access change, reader isolation, clarification, deletion.");
    } finally {
        await browser.close();
        try {
            unlinkSync(fixture);
        } catch (error) {
            if (error.code !== "ENOENT") throw error;
        }
        rmdirSync(temporary);
    }
}

smoke().catch(error => {
    console.error(error.message);
    process.exitCode = 1;
});
