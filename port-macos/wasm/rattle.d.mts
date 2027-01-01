// SPDX-License-Identifier: Apache-2.0
export type Sources = Record<string, string | Uint8Array>;
export interface Diagnostic {
  severity: 'error' | 'warning';
  message: string;
  file: string;
  line: number;
  column: number;
}
export class CompileError extends Error {
  readonly stage: 'bodies' | 'object' | 'link';
  readonly code: number;
  readonly stderr: string;
  readonly diagnostics: Diagnostic[];
}
export interface Build {
  wasm: Uint8Array;
  stderr: string;
  timings: { cached?: boolean; restored?: boolean; object: number; link?: number };
}
export interface Check extends Omit<Build, 'wasm'> { wasm: undefined }
export interface Compiler {
  (root: string, sources: Sources, options?: {check?: false}): Build;
  (root: string, sources: Sources, options: {check: true}): Check;
}
export function createCompiler(options?: {warm?: boolean}): Compiler;
export interface StageRecord {
  root: string;
  sources: Record<string,Uint8Array>;
  bodies: Uint8Array;
  object: Uint8Array;
  elf: Uint8Array;
  wasm: Uint8Array;
}
export interface Stages extends Build, StageRecord {
  timings: {bodies:number; object:number; link:number};
}
export function buildStages(root:string, sources:Sources): Stages;
export function replayStages(root:string, sources:Sources, record:StageRecord): Uint8Array;
export function doctor(): {
  node: string; v8: string; platform: string; arch: string;
  format: number; kit: string; vm: string; bytes: number; proofs: false; anttData: boolean;
};
export function checkProof(source: string | Uint8Array, options?: {timeout?: number}): Promise<{code: number; messages: string}>;
export interface RunOptions {
  dir?: string;
  tcp?: Record<string, {host: string; port: number}>;
  fast?: boolean;
  profile?: boolean;
  name?: string;
  args?: string[];
  stdin?: string | Uint8Array;
  instructions?: bigint;
  maxOutput?: number;
  maxMemory?: number;
}
export interface Output {stats?: {compiled:number;entries:number;instructions:number}; code: number; stdout: Uint8Array; stderr: Uint8Array}
export function runProgram(bytes: Uint8Array, options?: RunOptions): Output;
export interface Control { signal?: AbortSignal; timeout?: number }
export function createWorker(): {
  compile(root: string, sources: Sources, options?: Control & {check?: false}): Promise<Build>;
  compile(root: string, sources: Sources, options: Control & {check: true}): Promise<Check>;
  run(bytes: Uint8Array, options?: RunOptions & Control): Promise<Output>;
  close(): Promise<void>;
};
