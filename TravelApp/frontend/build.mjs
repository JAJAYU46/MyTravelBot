import { build } from "esbuild";
import { mkdir, copyFile } from "node:fs/promises";

await mkdir("dist", { recursive: true });
await build({ entryPoints: ["src/main.tsx"], bundle: true, minify: true, outfile: "dist/app.js" });
await copyFile("index.html", "dist/index.html");
