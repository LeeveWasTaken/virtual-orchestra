// What app/scripts/decodecheck.mjs gets in place of playwright-core (decodecheck.mjs in this folder): the few
// calls it makes, on the shell's page.
export const chromium = {
  async launch() {
    const shell = await globalThis.__shellLaunch();
    const handlers = { console: [], pageerror: [] };
    shell.on((m) => {
      if (m.method === "Runtime.consoleAPICalled") {
        const text = m.params.args.map((a) => a.value ?? a.description ?? "").join(" ");
        for (const h of handlers.console) h({ type: () => m.params.type, text: () => text });
      } else if (m.method === "Runtime.exceptionThrown") {
        const message = m.params.exceptionDetails.exception?.description ?? m.params.exceptionDetails.text;
        for (const h of handlers.pageerror) h({ message });
      }
    });
    const page = {
      on: (event, handler) => handlers[event]?.push(handler),
      async goto(url) {
        await shell.page.goto(url); // answered once the new document is committed
        await shell.page.waitFor(`document.readyState === "complete"`);
      },
      waitForFunction: (fn, _arg, options = {}) => shell.page.waitFor(`(${fn})()`, options.timeout),
      // like Playwright, numbers that JSON cannot carry (-Infinity for "no sample at all") arrive as they are
      async evaluate(fn, arg) {
        const text = await shell.page.evaluate(`(async () => JSON.stringify(await (${fn})(${JSON.stringify(arg)}), ` +
          `(_k, v) => (typeof v === "number" && !Number.isFinite(v) ? { $number: String(v) } : v)))()`);
        return JSON.parse(text, (_k, v) => (v && typeof v === "object" && "$number" in v ? Number(v.$number) : v));
      },
    };
    return { newPage: async () => page, close: () => shell.close() };
  },
};
