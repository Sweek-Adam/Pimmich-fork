// File d'envoi du téléphone : un fichier à la fois, par morceaux. Elle continue quand on change de page de l'interface.
// La liste de ce qui n'est pas arrivé est gardée dans ce navigateur, avec une copie des fichiers en échec quand il le permet.
import { computed, reactive } from "vue";
import { get, post } from "./api";
import { boot } from "./boot";
import { t } from "./i18n";

const CHUNK = 8 * 1024 * 1024;
const RETRY_DELAYS = [2000, 5000];
const LIST_KEY = `pimmich_uploads_${boot.user}`;

export type UploadStatus = "waiting" | "sending" | "failed" | "done";
export interface UploadItem {
  id: string; name: string; size: number; sent: number; status: UploadStatus; error: string;
  missing: boolean;  // fichier plus accessible (page rechargée) : à choisir de nouveau
}
interface ServerState { done: boolean; received: number }

export const queue = reactive({ items: [] as UploadItem[], running: false });
const files = new Map<string, Blob>();

export const remaining = computed(() => queue.items.filter((i) => i.status === "waiting" || i.status === "sending"));
export const failed = computed(() => queue.items.filter((i) => i.status === "failed"));
export const done = computed(() => queue.items.filter((i) => i.status === "done"));

class SendError extends Error {
  /** retry : nouvel essai utile ; stop : inutile de tenter les fichiers suivants (cadre injoignable, session expirée...). */
  constructor(message: string, public retry = false, public stop = false, public received = -1) { super(message); }
}

// --- Mémoire du navigateur ---

function saveList() {
  const list = queue.items.filter((i) => i.status !== "done").map(({ id, name, size, sent, error }) => ({ id, name, size, sent, error }));
  try { localStorage.setItem(LIST_KEY, JSON.stringify(list)); } catch { /* navigation privée */ }
}

function store<T>(mode: IDBTransactionMode, action: (files: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open("pimmich-envois", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("files");
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const db = open.result;
      const tx = db.transaction("files", mode);
      const request = action(tx.objectStore("files"));
      tx.oncomplete = () => { db.close(); resolve(request.result); };
      tx.onabort = tx.onerror = () => { db.close(); reject(tx.error); };
    };
  });
}
const fileKey = (id: string) => `${boot.user}/${id}`;

/** Garde une copie des fichiers en échec, pour pouvoir les relancer plus tard même page fermée. */
async function keepFailedFiles() {
  for (const item of failed.value) {
    const file = files.get(item.id);
    if (!file) continue;
    try { await store("readwrite", (s) => s.put(file, fileKey(item.id))); } catch { return; }  // plus de place : à choisir de nouveau
  }
}
const forgetFile = (id: string) => store("readwrite", (s) => s.delete(fileKey(id))).catch(() => undefined);

let loading: Promise<void> | null = null;
/** Retrouve les envois non terminés de la dernière fois. */
export function loadUploadList(): Promise<void> {
  loading ??= (async () => {
    let list: UploadItem[] = [];
    try { list = JSON.parse(localStorage.getItem(LIST_KEY) || "[]"); } catch { /* liste illisible */ }
    let kept: IDBValidKey[] = [];
    try { kept = await store("readonly", (s) => s.getAllKeys()); } catch { /* pas de stockage */ }
    for (const i of list) {
      queue.items.push({ ...i, status: "failed", error: i.error || t("Envoi interrompu."), missing: !kept.includes(fileKey(i.id)) });
    }
  })();
  return loading;
}

// --- Envoi ---

function makeId(file: File): string {
  let a = 0xdeadbeef, b = 0x41c6ce57;
  for (const c of `${file.name}|${file.size}|${file.lastModified}`) {
    const code = c.codePointAt(0) ?? 0;
    a = Math.imul(a ^ code, 2654435761);
    b = Math.imul(b ^ code, 1597334677);
  }
  return [a, b].map((n) => (n >>> 0).toString(16).padStart(8, "0")).join("");
}

function sendChunk(item: UploadItem, offset: number, data: ArrayBuffer): Promise<ServerState> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/uploads/${item.id}?${new URLSearchParams({ name: item.name, size: String(item.size), offset: String(offset) })}`);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.timeout = 180000;
    xhr.upload.onprogress = (e) => { item.sent = Math.min(item.size, offset + e.loaded); };
    xhr.onerror = xhr.ontimeout = () => reject(new SendError(t("Cadre injoignable : vérifiez le Wi-Fi."), true, true));
    xhr.onload = () => {
      let r: Partial<ServerState> & { success?: boolean; message?: string } = {};
      try { r = JSON.parse(xhr.responseText); } catch { /* page HTML */ }
      if (xhr.status === 200 && r.success) return resolve(r as ServerState);
      if (xhr.status === 409 && r.received !== undefined) return reject(new SendError(r.message || "", true, false, r.received));
      if (xhr.status === 401 || xhr.responseURL.includes("/login")) return reject(new SendError(t("Session expirée : reconnectez-vous, puis relancez."), false, true));
      const busy = xhr.status >= 500 && xhr.status !== 507;  // cadre qui redémarre
      reject(new SendError(r.message || t("Le cadre a refusé l'envoi (erreur {code}).", { code: xhr.status }), busy, busy || xhr.status === 507));
    };
    xhr.send(data);
  });
}

async function sendFile(item: UploadItem, file: Blob) {
  let offset = 0;
  let attempt = 0;
  try {
    const state = await get<ServerState>(`/api/uploads/${item.id}`);  // reprise là où l'envoi s'était arrêté
    if (state.done) return;
    offset = state.received < item.size ? state.received : 0;
  } catch { /* l'envoi lui-même donnera l'erreur */ }
  while (offset < item.size) {
    item.sent = offset;
    let data: ArrayBuffer;
    try { data = await file.slice(offset, offset + CHUNK).arrayBuffer(); } catch {
      files.delete(item.id);
      item.missing = true;
      throw new SendError(t("Fichier illisible sur ce téléphone : choisissez-le de nouveau."));
    }
    try {
      const state = await sendChunk(item, offset, data);
      if (state.done) return;
      offset = state.received;
      attempt = 0;
    } catch (e) {
      const error = e as SendError;
      if (!error.retry || attempt >= RETRY_DELAYS.length) throw error;
      if (error.received >= 0) offset = error.received;
      await new Promise((r) => window.setTimeout(r, RETRY_DELAYS[attempt]));
      attempt += 1;
    }
  }
}

const warnBeforeLeaving = (event: BeforeUnloadEvent) => event.preventDefault();

async function process() {
  if (queue.running) return;
  queue.running = true;
  window.addEventListener("beforeunload", warnBeforeLeaving);
  let lock: WakeLockSentinel | null = null;
  const stayAwake = async () => {  // écran allumé : un téléphone en veille coupe l'envoi
    if (document.visibilityState === "visible") lock = await navigator.wakeLock?.request("screen").catch(() => null) ?? null;
  };
  document.addEventListener("visibilitychange", stayAwake);
  await stayAwake();
  let count = 0;
  for (let item = nextItem(); item; item = nextItem()) {
    item.status = "sending";
    item.error = "";
    try {
      const file = files.get(item.id) ?? await store<Blob | undefined>("readonly", (s) => s.get(fileKey(item!.id))).catch(() => undefined);
      if (!file) {
        item.missing = true;
        throw new SendError(t("Fichier à choisir de nouveau."));
      }
      await sendFile(item, file);
      item.sent = item.size;
      item.status = "done";
      count += 1;
      files.delete(item.id);
      forgetFile(item.id);
    } catch (e) {
      const error = e as SendError;
      item.status = "failed";
      item.error = error.message;
      if (error.stop) for (const other of remaining.value) Object.assign(other, { status: "failed", error: error.message });
    }
    saveList();
  }
  if (count) await post("/api/uploads/finish", { count }).catch(() => null);  // sans réponse, le cadre prépare tout seul après 3 minutes
  await keepFailedFiles();
  document.removeEventListener("visibilitychange", stayAwake);
  (lock as WakeLockSentinel | null)?.release().catch(() => undefined);
  window.removeEventListener("beforeunload", warnBeforeLeaving);
  queue.running = false;
  if (nextItem()) process();  // ajouté pendant la fin de l'envoi
}
const nextItem = () => queue.items.find((i) => i.status === "waiting");

/** Ajoute des fichiers. Un envoi en échec du même nom et du même poids reprend sa place. */
export async function addFiles(list: File[]) {
  await loadUploadList();
  for (const file of list) {
    const known = queue.items.find((i) => i.status === "failed" && i.name === file.name && i.size === file.size);
    const id = known?.id ?? makeId(file);
    if (!known && queue.items.some((i) => i.id === id && i.status !== "done")) continue;  // déjà dans la file
    files.set(id, file);
    if (known) Object.assign(known, { status: "waiting", error: "", missing: false });
    else {
      queue.items = queue.items.filter((i) => i.id !== id);
      const empty = file.size === 0;
      queue.items.push({ id, name: file.name, size: file.size, sent: 0, status: empty ? "failed" : "waiting", error: empty ? t("Fichier vide.") : "", missing: empty });
    }
  }
  saveList();
  process();
}

export function retry(items: UploadItem[]) {
  for (const item of items) if (item.status === "failed" && !item.missing) Object.assign(item, { status: "waiting", error: "" });
  process();
}

export function discard(item: UploadItem) {
  queue.items = queue.items.filter((i) => i.id !== item.id);
  files.delete(item.id);
  forgetFile(item.id);
  saveList();
}

export function clearDone() {
  queue.items = queue.items.filter((i) => i.status !== "done");
}
