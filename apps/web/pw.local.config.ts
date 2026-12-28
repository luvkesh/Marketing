import base from "./playwright.config";
export default { ...base, webServer: undefined, use: { ...base.use, baseURL: "http://localhost:3000", launchOptions: { executablePath: "/opt/pw-browsers/chromium" } } };
