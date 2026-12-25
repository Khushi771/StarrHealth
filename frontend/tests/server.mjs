const port = Number(process.env.WORKBENCH_PORT ?? 5173);
if (!Number.isInteger(port) || port < 1 || port > 65535) {
  throw new Error("Invalid WORKBENCH_PORT");
}
export const base = "http://127.0.0.1:" + port;
