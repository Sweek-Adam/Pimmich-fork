<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from "vue";
import { get, post } from "../api";
import { boot } from "../boot";
import { t } from "../i18n";
import { notify, run } from "../toast";

// Prénoms : groupes de visages à nommer, personnes connues, corrections (voir utils/family.py)
interface Person { id: string; name: string; birth: string | null; parents: string[]; partner: string | null; count: number; manual: number; face: string | null }
interface State {
  installed: boolean; install: { running: boolean; error: string | null };
  index: { running: boolean; done: number; total: number }; people: Person[]; groups: string[][];
}
const SHOWN = 8;
const state = ref<State | null>(null);
const names = reactive<Record<string, string>>({});
const excluded = reactive(new Set<string>());  // visages retirés d'un groupe avant de le nommer
const open = ref<Person | null>(null);
const faces = ref<{ id: string; manual: boolean }[]>([]);
const wrong = reactive(new Set<string>());
const form = reactive({ name: "", birth: "", parent1: "", parent2: "", partner: "" });
const links: { key: "parent1" | "parent2" | "partner"; label: () => string }[] = [  // pour l'arbre de famille
  { key: "parent1", label: () => t("Parent (facultatif)") }, { key: "parent2", label: () => t("Autre parent (facultatif)") }, { key: "partner", label: () => t("En couple avec (facultatif)") }];
const more = reactive(new Set<string>());
const busy = ref(false);
let timer: number | undefined;

const working = computed(() => !!state.value && (state.value.install.running || state.value.index.running));
const url = (face: string) => `/api/family_names/face/${face}`;

async function load() {
  window.clearTimeout(timer);
  try { state.value = await get<State>("/api/family_names"); } catch (e) { notify((e as Error).message, true); }
  if (working.value) timer = window.setTimeout(load, 4000);
}
onMounted(load);
onUnmounted(() => window.clearTimeout(timer));

async function act(action: () => Promise<{ success: boolean; message?: string }>) {
  busy.value = true;
  const done = await run(action);
  await load();
  busy.value = false;
  return done;
}

function toggle(set: Set<string>, face: string) { if (!set.delete(face)) set.add(face); }

async function give(group: string[]) {
  const key = group[0];
  const chosen = group.filter((f) => !excluded.has(f));
  if (!names[key]?.trim() || !chosen.length) return notify(t("Donnez un prénom."), true);
  if (await act(() => post("/api/family_names/name", { faces: chosen, name: names[key] }))) delete names[key];
}

async function show(person: Person) {
  open.value = person;
  wrong.clear();
  Object.assign(form, { name: person.name, birth: person.birth || "", parent1: person.parents[0] || "", parent2: person.parents[1] || "", partner: person.partner || "" });
  faces.value = [];
  try { faces.value = (await get<{ faces: { id: string; manual: boolean }[] }>(`/api/family_names/people/${person.id}`)).faces; } catch (e) { notify((e as Error).message, true); }
}

async function save() {
  const person = open.value!;
  if (wrong.size) await post(`/api/family_names/people/${person.id}`, { reject: [...wrong] }).catch((e) => notify((e as Error).message, true));
  if (await act(() => post(`/api/family_names/people/${person.id}`, { name: form.name, birth: form.birth, parents: [form.parent1, form.parent2].filter(Boolean), partner: form.partner }))) open.value = null;
}

async function remove() {
  if (!window.confirm(t("Supprimer ce prénom ? Les photos ne sont pas touchées."))) return;
  if (await act(() => post(`/api/family_names/people/${open.value!.id}`, { delete: true }))) open.value = null;
}

async function forget() {
  if (window.confirm(t("Effacer tous les prénoms et tous les visages du cadre ? Les photos ne sont pas touchées."))) await act(() => post("/api/family_names/forget"));
}
</script>

<template>
  <div v-if="!state" class="card"><div class="skeleton" style="height: 260px"></div></div>
  <template v-else>
    <section v-if="!state.installed" class="card intro">
      <div class="card-head"><h2><i class="fas fa-user-tag"></i>{{ t("Qui est sur les photos ?") }}</h2></div>
      <p>{{ t("Le cadre réunit les visages qui se ressemblent. Vous donnez un prénom à chaque groupe, et il retrouve la personne sur les autres photos.") }}</p>
      <p class="small muted">{{ t("Tout est calculé sur le cadre : ni les photos, ni les visages, ni les prénoms ne sont envoyés sur internet. Vous pouvez tout effacer à tout moment.") }}</p>
      <button v-if="boot.admin" class="btn primary" type="button" :disabled="state.install.running || busy" @click="act(() => post('/api/family_names/install'))">
        <i class="fas" :class="state.install.running ? 'fa-spinner fa-spin' : 'fa-download'"></i> {{ state.install.running ? t("Téléchargement…") : t("Commencer (37 Mo à télécharger une fois)") }}
      </button>
      <p v-else class="small muted">{{ t("Un administrateur doit d'abord l'activer.") }}</p>
      <p v-if="state.install.error" class="small warn">{{ state.install.error }}</p>
    </section>

    <template v-else>
      <div v-if="state.index.running" class="alert info progress">
        <i class="fas fa-spinner fa-spin"></i>
        <span>{{ t("Lecture des visages : {done} photos sur {total}. Vous pouvez déjà commencer.", { done: state.index.done, total: state.index.total || "…" }) }}</span>
      </div>

      <section v-if="open" class="card">
        <div class="card-head"><h2><i class="fas fa-user"></i>{{ open.name }}</h2>
          <button class="btn" type="button" @click="open = null"><i class="fas fa-arrow-left"></i> {{ t("Retour") }}</button></div>
        <div class="form">
          <label>{{ t("Prénom") }}<input v-model="form.name" type="text" maxlength="40"></label>
          <label>{{ t("Date de naissance (facultatif)") }}<input v-model="form.birth" type="date"></label>
          <label v-for="link in links" :key="link.key">{{ link.label() }}
            <select v-model="form[link.key]"><option value="">{{ t("Non précisé") }}</option>
              <option v-for="p in state.people.filter((o) => o.id !== open!.id)" :key="p.id" :value="p.id">{{ p.name }}</option></select>
          </label>
        </div>
        <p class="small muted">{{ t("Touchez les visages qui ne sont pas cette personne, puis enregistrez.") }}</p>
        <div class="faces">
          <button v-for="f in faces" :key="f.id" type="button" class="face" :class="{ off: wrong.has(f.id) }" :aria-pressed="wrong.has(f.id)" :aria-label="t('Ce n\'est pas cette personne')" @click="toggle(wrong, f.id)">
            <img :src="url(f.id)" alt="" loading="lazy"><i v-if="wrong.has(f.id)" class="fas fa-times"></i>
          </button>
        </div>
        <div class="row actions">
          <button class="btn primary" type="button" :disabled="busy" @click="save"><i class="fas fa-check"></i> {{ t("Enregistrer") }}</button>
          <span class="spacer"></span>
          <button class="btn danger" type="button" :disabled="busy" @click="remove"><i class="fas fa-trash"></i> {{ t("Supprimer") }}</button>
        </div>
      </section>

      <template v-else>
        <section v-if="state.people.length" class="card">
          <div class="card-head"><h2><i class="fas fa-users"></i>{{ t("Votre famille") }}</h2></div>
          <div class="people">
            <button v-for="p in state.people" :key="p.id" type="button" class="person" @click="show(p)">
              <img v-if="p.face" :src="url(p.face)" alt=""><span v-else class="empty"><i class="fas fa-user"></i></span>
              <strong>{{ p.name }}</strong><small class="muted">{{ t("{n} photo(s)", { n: p.count }) }}</small>
            </button>
          </div>
        </section>

        <section class="card">
          <div class="card-head"><h2><i class="fas fa-question-circle"></i>{{ t("Qui est-ce ?") }}</h2></div>
          <p v-if="!state.groups.length" class="muted">{{ state.index.running ? t("Les premiers visages arrivent bientôt.") : t("Aucun visage à nommer pour l'instant.") }}</p>
          <p v-else class="small muted">{{ t("Touchez un visage pour le retirer du groupe s'il s'agit de quelqu'un d'autre.") }}</p>
          <datalist id="known"><option v-for="p in state.people" :key="p.id" :value="p.name"></option></datalist>
          <div v-for="g in state.groups" :key="g[0]" class="group">
            <div class="faces">
              <button v-for="f in more.has(g[0]) ? g : g.slice(0, SHOWN)" :key="f" type="button" class="face" :class="{ off: excluded.has(f) }" :aria-pressed="excluded.has(f)" :aria-label="t('Retirer du groupe')" @click="toggle(excluded, f)">
                <img :src="url(f)" alt="" loading="lazy"><i v-if="excluded.has(f)" class="fas fa-times"></i>
              </button>
              <button v-if="g.length > SHOWN && !more.has(g[0])" type="button" class="btn" @click="more.add(g[0])">+{{ g.length - SHOWN }}</button>
            </div>
            <form class="row" @submit.prevent="give(g)">
              <input v-model="names[g[0]]" type="text" list="known" maxlength="40" :placeholder="t('Prénom')" :aria-label="t('Prénom')">
              <button class="btn primary" type="submit" :disabled="busy"><i class="fas fa-check"></i> {{ t("C'est cette personne") }}</button>
              <button class="btn" type="button" :disabled="busy" @click="act(() => post('/api/family_names/ignore', { faces: g }))">{{ t("Ne plus proposer") }}</button>
            </form>
          </div>
        </section>

        <p class="row small bottom">
          <button class="btn" type="button" :disabled="working || busy" @click="act(() => post('/api/family_names/index'))"><i class="fas fa-sync-alt"></i> {{ t("Lire les nouvelles photos") }}</button>
          <span class="spacer"></span>
          <button v-if="boot.admin" class="btn danger" type="button" :disabled="busy" @click="forget"><i class="fas fa-trash"></i> {{ t("Tout effacer") }}</button>
        </p>
      </template>
    </template>
  </template>
</template>

<style scoped>
.intro { display: grid; gap: .6rem; justify-items: start; }
.progress { margin-bottom: 1rem; }
.warn { color: var(--warn); }
.card + .card { margin-top: 1rem; }
.people { display: grid; grid-template-columns: repeat(auto-fill, minmax(110px, 1fr)); gap: .8rem; }
.person { display: grid; justify-items: center; gap: .2rem; background: none; border: 0; color: inherit; font: inherit; cursor: pointer; padding: .4rem; border-radius: 12px; }
.person:hover { background: var(--surface-2); }
.person img, .person .empty { width: 84px; height: 84px; border-radius: 50%; object-fit: cover; background: var(--surface-2); display: grid; place-items: center; }
.person strong { overflow-wrap: anywhere; }
.group { display: grid; gap: .6rem; padding: .9rem 0; border-top: 1px solid var(--border); }
.faces { display: flex; flex-wrap: wrap; gap: .45rem; align-items: center; }
.face { position: relative; width: 68px; height: 68px; padding: 0; border: 0; border-radius: 12px; overflow: hidden; cursor: pointer; background: var(--surface-2); }
.face img { width: 100%; height: 100%; object-fit: cover; display: block; }
.face.off img { opacity: .25; }
.face i { position: absolute; inset: 0; display: grid; place-items: center; color: var(--danger); font-size: 1.4rem; }
.form { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(220px, 100%), 1fr)); gap: .8rem; margin-bottom: .8rem; }
.form label { display: grid; gap: .3rem; font-weight: 600; }
.form input { font: inherit; color: var(--text); background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: .45rem .7rem; }
.actions, .bottom { margin-top: 1rem; }
</style>
