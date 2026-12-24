/**
 * Bailian Token Plan provider — 阿里云百炼 TokenPlan 套餐生图
 *
 * 走百炼 CLI (bl image generate) + TokenPlan 专属 BaseUrl
 *
 * 与 dashscope.ts 的区别：
 * - dashscope.ts 走**官方通用付费端点** https://dashscope.aliyuncs.com（按量计费）
 * - bailian.ts 走 **TokenPlan 专属端点** https://token-plan.*.maas.aliyuncs.com/compatible-mode/v1
 *   （TokenPlan 套餐内，**不额外扣生图费**）
 *
 * 模型：
 * - 主用 qwen-image-3.0-pro（中文文字渲染质量高，尺寸精确按 --size 输出）
 * - 备胎 wan2.7-image-pro（支持参考图，最多 9 张）
 *
 * 凭证来源：
 * - 优先读环境变量 BAILIAN_TOKENPLAN_API_KEY / BAILIAN_TOKENPLAN_BASE_URL
 * - 兜底读 ~/.whiteboard-video/tokenplan.txt（可选，用户自建）
 * - **绝不硬编码 key 到代码**，绝不写日志
 */

import path from "node:path";
import { readFile, writeFile, mkdir, rm } from "node:fs/promises";
import { existsSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import type { CliArgs, Quality } from "../types";

const execFileAsync = promisify(execFile);

type BailianModelFamily = "qwen3" | "wan27";

type BailianModelSpec = {
  family: BailianModelFamily;
  defaultSize: string;
};

const DEFAULT_MODEL = "qwen-image-3.0-pro";
const FALLBACK_MODEL = "wan2.7-image-pro";

/** TokenPlan 专属端点（≠ 官方通用付费端点） */
const TOKENPLAN_BASE_URL =
  "https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1";

const TOKENPLAN_CRED_FILE = path.join(homedir(), ".whiteboard-video", "tokenplan.txt");

const QWEN3_SPEC: BailianModelSpec = {
  family: "qwen3",
  defaultSize: "2048*1152",
};

const WAN27_SPEC: BailianModelSpec = {
  family: "wan27",
  defaultSize: "2048*2048",
};

const MODEL_SPEC_ALIASES: Record<string, BailianModelSpec> = {
  "qwen-image-3.0-pro": QWEN3_SPEC,
  "qwen-image-3.0": QWEN3_SPEC,
  "qwen-image-3": QWEN3_SPEC,
  "wan2.7-image-pro": WAN27_SPEC,
  "wan2.7-image": WAN27_SPEC,
};

const QWEN3_TARGET_PIXELS: Record<Quality, number> = {
  normal: 1024 * 1024,
  "2k": 2048 * 1152,
};

/** qwen-image-3.0-pro 推荐尺寸表（aspect ratio → W*H） */
const QWEN3_RECOMMENDED: Record<string, Record<Quality, string>> = {
  "1:1": { normal: "1024*1024", "2k": "2048*2048" },
  "2:3": { normal: "864*1296", "2k": "1728*2592" },
  "3:2": { normal: "1296*864", "2k": "2592*1728" },
  "3:4": { normal: "960*1280", "2k": "1920*2560" },
  "4:3": { normal: "1280*960", "2k": "2560*1920" },
  "9:16": { normal: "768*1344", "2k": "1440*2560" },
  "16:9": { normal: "1280*720", "2k": "1920*1080" },
  "21:9": { normal: "1680*720", "2k": "2688*1152" },
  "2.35:1": { normal: "1880*800", "2k": "1880*800" },
  "235:100": { normal: "1880*800", "2k": "1880*800" },
};

const MIN_TOTAL_PIXELS = 512 * 512;
const MAX_QWEN3_TOTAL_PIXELS = 4096 * 4096;
const SIZE_STEP = 16;

export function getDefaultModel(): string {
  return process.env.BAILIAN_IMAGE_MODEL || DEFAULT_MODEL;
}

/** 返回备胎模型名（TokenPlan 套餐失效或 qwen-image-3.0 报错时用） */
export function getFallbackModel(): string {
  return process.env.BAILIAN_IMAGE_FALLBACK_MODEL || FALLBACK_MODEL;
}

function getModelSpec(model: string): BailianModelSpec {
  return MODEL_SPEC_ALIASES[model.trim().toLowerCase()] || QWEN3_SPEC;
}

export function getModelFamily(model: string): BailianModelFamily {
  return getModelSpec(model).family;
}

/**
 * 凭证解析：环境变量优先 → 兜底读 ~/.whiteboard-video/tokenplan.txt
 * ★ 绝不硬编码 key，绝不 log key
 */
function resolveCredential(): { apiKey: string; baseUrl: string } {
  let apiKey = process.env.BAILIAN_TOKENPLAN_API_KEY || "";
  let baseUrl = process.env.BAILIAN_TOKENPLAN_BASE_URL || "";

  if (!apiKey && existsSync(TOKENPLAN_CRED_FILE)) {
    try {
      const raw = readFileSyncSafe(TOKENPLAN_CRED_FILE);
      for (const line of raw.split("\n")) {
        const trimmed = line.trim();
        if (!trimmed || trimmed.startsWith("#")) continue;
        const eq = trimmed.indexOf("=");
        if (eq === -1) continue;
        const key = trimmed.slice(0, eq).trim();
        const value = trimmed.slice(eq + 1).trim();
        if (key === "BAILIAN_TOKENPLAN_API_KEY" && !apiKey) apiKey = value;
        if (key === "BAILIAN_TOKENPLAN_BASEURL" && !baseUrl) baseUrl = value;
        if (key === "BAILIAN_TOKENPLAN_BASE_URL" && !baseUrl) baseUrl = value;
      }
    } catch {
      // 读不到就当没配置
    }
  }

  if (!apiKey) {
    throw new Error(
      "Bailian TokenPlan API key is required. Set BAILIAN_TOKENPLAN_API_KEY env var " +
        `or write BAILIAN_TOKENPLAN_API_KEY=<key> into ${TOKENPLAN_CRED_FILE}. ` +
        "Setup: bl auth login --config token-plan --api-key <key>",
    );
  }

  // ★ 用户明确要求：TokenPlan 专属 baseurl，不是官方通用付费端点 ★
  if (!baseUrl) baseUrl = TOKENPLAN_BASE_URL;
  baseUrl = baseUrl.replace(/\/+$/g, "");

  return { apiKey, baseUrl };
}

function readFileSyncSafe(filePath: string): string {
  return readFileSync(filePath, "utf-8");
}

export function validateArgs(_model: string, args: CliArgs): void {
  if (args.referenceImages.length > 0) {
    throw new Error(
      "bailian provider: reference images require --model wan2.7-image-pro " +
        "(qwen-image-3.0-pro in baoyu-image-gen does not accept reference images).",
    );
  }
}

export function getDefaultOutputExtension(_model: string, _args: CliArgs): string {
  return ".png";
}

export function parseAspectRatio(ar: string): { width: number; height: number } | null {
  const match = ar.match(/^(\d+(?:\.\d+)?):(\d+(?:\.\d+)?)$/);
  if (!match) return null;
  const w = parseFloat(match[1]!);
  const h = parseFloat(match[2]!);
  if (w <= 0 || h <= 0) return null;
  return { width: w, height: h };
}

function normalizeQuality(quality: CliArgs["quality"]): Quality {
  return quality === "normal" ? "normal" : "2k";
}

function validateSizeFormat(size: string): void {
  if (!/^\d+\*\d+$/.test(size)) {
    throw new Error(`Invalid size format "${size}". Expected WIDTH*HEIGHT (e.g. 1920*1080).`);
  }
}

function normalizeSize(size: string): string {
  const [wRaw, hRaw] = size.split("*");
  const w = Math.round(Number(wRaw));
  const h = Math.round(Number(hRaw));
  const roundToStep = (n: number) => Math.max(SIZE_STEP, Math.round(n / SIZE_STEP) * SIZE_STEP);
  return `${roundToStep(w)}*${roundToStep(h)}`;
}

function validateTotalPixels(size: string, model: string): string {
  validateSizeFormat(size);
  const normalized = normalizeSize(size);
  const [wRaw, hRaw] = normalized.split("*");
  const total = Number(wRaw) * Number(hRaw);
  if (total < MIN_TOTAL_PIXELS || total > MAX_QWEN3_TOTAL_PIXELS) {
    throw new Error(
      `Bailian qwen-image-3.0-pro requires total pixels between ${MIN_TOTAL_PIXELS} and ` +
        `${MAX_QWEN3_TOTAL_PIXELS}. Received "${size}" (${total} px) for model ${model}.`,
    );
  }
  return normalized;
}

function getSizeFromAspectRatio(ar: string, quality: Quality, spec: BailianModelSpec): string {
  const table = spec.family === "wan27" ? QWEN3_RECOMMENDED : QWEN3_RECOMMENDED;
  const entry = table[ar];
  if (entry) return entry[quality];

  const parsed = parseAspectRatio(ar);
  if (!parsed) {
    throw new Error(
      `Invalid aspect ratio "${ar}". Use W:H (e.g. 16:9) or pass --size WIDTH*HEIGHT.`,
    );
  }

  const targetPixels = QWEN3_TARGET_PIXELS[quality];
  const ratio = parsed.width / parsed.height;
  const rawW = Math.sqrt(targetPixels * ratio);
  const rawH = Math.sqrt(targetPixels / ratio);
  const step = SIZE_STEP;
  let w = Math.max(step, Math.round(rawW / step) * step);
  let h = Math.max(step, Math.round(rawH / step) * step);
  return `${w}*${h}`;
}

export function resolveSizeForModel(
  model: string,
  args: Pick<CliArgs, "size" | "aspectRatio" | "quality">,
): string {
  const spec = getModelSpec(model);
  const quality = normalizeQuality(args.quality);

  if (args.size) return validateTotalPixels(args.size, model);

  if (!args.aspectRatio) return spec.defaultSize;

  return getSizeFromAspectRatio(args.aspectRatio, quality, spec);
}

/** 解析 bl CLI 路径（npm 全局 bin 或 PATH） */
function resolveBlBinary(): string {
  const candidates = [
    process.env.BAILIAN_CLI_PATH,
    process.env.WHITEBOARD_BL_BIN,
    "/usr/local/bin/bl",
    "/usr/bin/bl",
  ].filter(Boolean) as string[];

  for (const c of candidates) {
    if (existsSync(c)) return c;
  }
  return "bl";
}

type BlGenerateResult = {
  urls?: string[];
  saved?: string[];
  total?: number;
  error?: { code: number; message: string; http_status?: number; api_code?: string };
};

/**
 * ★ 核心：调百炼 CLI 生图
 * 通过 `bl image generate --config token-plan` 走 TokenPlan 套餐
 */
export async function generateImage(
  prompt: string,
  model: string,
  args: CliArgs,
): Promise<Uint8Array> {
  const { apiKey, baseUrl } = resolveCredential();
  const size = resolveSizeForModel(model, args);
  const blBin = resolveBlBinary();

  // 输出到临时目录，CLI 负责下载
  const tmpDir = path.join(
    args.imagePath ? path.dirname(path.resolve(args.imagePath)) : process.cwd(),
    ".bailian-tmp",
  );
  await mkdir(tmpDir, { recursive: true });

  const cliArgs = [
    "image",
    "generate",
    "--prompt",
    prompt,
    "--model",
    model,
    "--size",
    size,
    // ★ TokenPlan 端点 + TokenPlan key（用户已付费套餐，不额外扣费）
    "--base-url",
    baseUrl,
    "--api-key",
    apiKey,
    "--out-dir",
    tmpDir,
    "--out-prefix",
    "img",
    "--watermark",
    "false",
    "--output",
    "json",
  ];

  if (args.quality === "normal" || model.includes("wan2")) {
    cliArgs.push("--prompt-extend", "false");
  }

  console.log(
    `Generating image with Bailian TokenPlan (${model})...`,
    { size, baseUrl: baseUrl.replace(/\/v1$/, "/...") },
  );

  let stdout = "";
  let stderr = "";
  try {
    const res = await execFileAsync(blBin, cliArgs, {
      maxBuffer: 32 * 1024 * 1024,
      env: {
        ...process.env,
        NO_COLOR: "1",
      },
    });
    stdout = res.stdout;
    stderr = res.stderr;
  } catch (err) {
    const e = err as { stdout?: string; stderr?: string; message?: string };
    stdout = e.stdout || "";
    stderr = e.stderr || "";
    if (!stdout && !stderr) {
      throw new Error(
        `Bailian CLI invocation failed: ${e.message}. ` +
          `Is bailian-cli installed? (npm install -g bailian-cli)`,
      );
    }
  }

  // 解析 CLI JSON 输出
  const jsonMatch = stdout.match(/\{[\s\S]*\}/);
  if (!jsonMatch) {
    throw new Error(
      `Bailian CLI returned no JSON. stdout=${stdout.slice(0, 400)} stderr=${stderr.slice(0, 400)}`,
    );
  }

  let parsed: BlGenerateResult;
  try {
    parsed = JSON.parse(jsonMatch[0]) as BlGenerateResult;
  } catch (parseErr) {
    throw new Error(
      `Failed to parse Bailian CLI output: ${parseErr}. stdout=${stdout.slice(0, 400)}`,
    );
  }

  if (parsed.error) {
    throw new Error(
      `Bailian API error (${parsed.error.http_status ?? "?"}/${parsed.error.api_code ?? "?"}): ` +
        `${parsed.error.message}`,
    );
  }

  const saved = parsed.saved ?? [];
  if (saved.length === 0) {
    throw new Error(
      `Bailian CLI reported success but saved no files. urls=${JSON.stringify(parsed.urls ?? [])}`,
    );
  }

  // 读取 CLI 下载的图片
  const downloaded = saved[0]!;
  const bytes = await readFile(downloaded);

  // 清理临时目录
  await rm(tmpDir, { recursive: true, force: true }).catch(() => {});

  return new Uint8Array(bytes);
}