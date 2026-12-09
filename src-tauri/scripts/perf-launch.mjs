// What app/scripts/perf.mjs gets in place of its Chrome launcher (perf.mjs in this folder).
export const launch = (options) => globalThis.__shellLaunch(options);
