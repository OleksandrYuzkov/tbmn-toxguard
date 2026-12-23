const { execSync } = require("child_process");

const files = ["PostRegistry", "ModerationEngine", "AppealCourt", "Integration", "EdgeCases"].map((f) => `test/${f}.test.js`);
execSync(`npx hardhat test ${files.join(" ")}`, { stdio: "inherit", env: { ...process.env, REPORT_GAS: "1" } });
execSync("npx hardhat test test/Gas.test.js", { stdio: "inherit" });
