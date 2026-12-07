import { chmod, mkdtemp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  isWebUrl,
  type PastedJob,
  parsePasteOutput,
  pastedJob,
  pasteJob,
} from "./paste";

const STEM = "Jane_Doe_ML_Engineer_ab12cd34";
const JOB: PastedJob = {
  title: "ML Engineer",
  company: "Grist",
  link: "",
  description: "Build models. $(touch pwned) `id`",
  coverLetter: true,
};
// Stands in for `python -m applypilot.web_export --paste`: records argv and stdin, prints progress, then the result line.
const ECHO_STUB = `#!/usr/bin/env node
const fs = require("node:fs");
const dir = process.argv[4];
const stdin = fs.readFileSync(0, "utf-8");
fs.writeFileSync(dir + "/args.json", JSON.stringify(process.argv.slice(2)));
fs.writeFileSync(dir + "/stdin.json", stdin);
fs.appendFileSync(dir + "/runs.txt", "run\\n");
setTimeout(() => {
  console.log("Extracting skills for 1 job");
  console.log(JSON.stringify({ url: "pasted://0123456789abcdef", stem: "${STEM}", coverError: null }));
  console.log("");
}, 200);
`;

let dir: string;

async function stub(body: string): Promise<void> {
  const file = path.join(dir, "python");
  await writeFile(file, body);
  await chmod(file, 0o755);
  process.env.APPLYPILOT_PYTHON = file;
}

beforeEach(async () => {
  dir = await mkdtemp(path.join(tmpdir(), "web-paste-"));
  process.env.APPLYPILOT_WEB_DATA = dir;
});

afterEach(() => {
  delete process.env.APPLYPILOT_WEB_DATA;
  delete process.env.APPLYPILOT_PYTHON;
});

function form(fields: Record<string, string>): FormData {
  const data = new FormData();
  for (const [name, value] of Object.entries(fields)) data.set(name, value);
  return data;
}

describe("pastedJob", () => {
  it("trims every text field and reads a checked box as true", () => {
    expect(
      pastedJob(
        form({
          title: "  ML Engineer ",
          company: "Grist\n",
          link: " https://example.com/job/1 ",
          description: "\n Build models. \n",
          coverLetter: "on",
        }),
      ),
    ).toEqual({
      title: "ML Engineer",
      company: "Grist",
      link: "https://example.com/job/1",
      description: "Build models.",
      coverLetter: true,
    });
  });

  it("turns the CRLF line breaks a textarea submits into LF", () => {
    const job = pastedJob(
      form({
        title: "T",
        company: "C",
        link: "",
        description: "Build models.\r\n\r\n- Python\r\n- SQL",
      }),
    );
    expect(job.description).toBe("Build models.\n\n- Python\n- SQL");
  });

  it("reads an unchecked box as false", () => {
    const job = pastedJob(
      form({ title: "T", company: "C", link: "", description: "D" }),
    );
    expect(job.coverLetter).toBe(false);
  });

  it("fails when a text field is missing from the form", () => {
    expect(() =>
      pastedJob(form({ title: "T", company: "C", description: "D" })),
    ).toThrow(/link/);
  });
});

describe("parsePasteOutput", () => {
  it("reads the last non-empty line after other output", () => {
    const stdout = `Extracting skills\n{"url":"https://example.com/j","stem":"${STEM}","coverError":"validation failed: too short"}\n\n`;
    expect(parsePasteOutput(stdout)).toEqual({
      url: "https://example.com/j",
      stem: STEM,
      coverError: "validation failed: too short",
    });
  });

  it.each(["../secret", "a/b"])("rejects the stem %s", (stem) => {
    expect(() =>
      parsePasteOutput(JSON.stringify({ url: "u", stem, coverError: null })),
    ).toThrow();
  });

  it("rejects a last line that is not JSON", () => {
    expect(() => parsePasteOutput("{}\nTailored 1 job\n")).toThrow();
  });

  it("rejects a result missing coverError", () => {
    expect(() =>
      parsePasteOutput(JSON.stringify({ url: "u", stem: STEM })),
    ).toThrow();
  });
});

describe("pasteJob", () => {
  it("sends the job on stdin and nothing of it in argv", async () => {
    await stub(ECHO_STUB);
    expect(await pasteJob(JOB)).toEqual({ stem: STEM, coverError: null });
    expect(
      JSON.parse(await readFile(path.join(dir, "args.json"), "utf-8")),
    ).toEqual(["-m", "applypilot.web_export", dir, "--paste"]);
    expect(
      JSON.parse(await readFile(path.join(dir, "stdin.json"), "utf-8")),
    ).toEqual(JOB);
  });

  it("returns the export's last stderr line when it refuses", async () => {
    await stub(
      "#!/bin/sh\ncat >/dev/null\necho 'Traceback (most recent call last):' >&2\necho 'Not tailored: failed_fit: page overflow' >&2\nexit 1\n",
    );
    expect(await pasteJob(JOB)).toEqual({
      error: "Not tailored: failed_fit: page overflow",
    });
  });

  it("returns the reason when the export exits before reading a long description", async () => {
    await stub("#!/bin/sh\necho 'ValueError: title is empty' >&2\nexit 1\n");
    const long = { ...JOB, description: "x".repeat(4 * 1024 * 1024) };
    expect(await pasteJob(long)).toEqual({
      error: "ValueError: title is empty",
    });
  });

  it("names unexpected output from a successful export", async () => {
    await stub("#!/bin/sh\ncat >/dev/null\necho 'Tailored 1 job'\n");
    const outcome = await pasteJob(JOB);
    expect(outcome).toHaveProperty("error");
    expect("error" in outcome && outcome.error).toContain("Tailored 1 job");
  });

  it("runs one export for two identical submissions in flight", async () => {
    await stub(ECHO_STUB);
    const [first, second] = await Promise.all([pasteJob(JOB), pasteJob(JOB)]);
    expect(first).toEqual({ stem: STEM, coverError: null });
    expect(second).toEqual(first);
    expect(await readFile(path.join(dir, "runs.txt"), "utf-8")).toBe("run\n");
  });
});

describe("isWebUrl", () => {
  it("accepts an https link", () => {
    expect(isWebUrl("https://www.linkedin.com/jobs/view/123")).toBe(true);
  });

  it("rejects a pasted job's synthetic url", () => {
    expect(isWebUrl("pasted://0123456789abcdef")).toBe(false);
  });
});
