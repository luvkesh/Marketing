import base from "./playwright.config";
export default { ...base, webServer: undefined, workers: 2, use: { ...base.use, launchOptions: { executablePath: "/opt/pw-browsers/chromium-1243/chrome-linux64/chrome" } } };
