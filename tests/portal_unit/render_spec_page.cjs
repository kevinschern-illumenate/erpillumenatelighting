// Renders the page the Format node made (HTML on stdin) in Chromium and prints the final body
// HTML, so a test can read what the page's script drew. Exit 3 when Playwright is not installed
// (the caller skips the test).
const chunks = [];
process.stdin.on("data", (chunk) => chunks.push(chunk));
process.stdin.on("end", async () => {
  let chromium;
  try {
    ({ chromium } = require("playwright"));
  } catch (error) {
    process.exit(3);
  }
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    await page.setContent(Buffer.concat(chunks).toString("utf8"), {
      waitUntil: "domcontentloaded",
    });
    process.stdout.write(await page.evaluate(() => document.body.innerHTML));
  } finally {
    await browser.close();
  }
});
