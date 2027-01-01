<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { get, post } from "../api";
import { currentLang, t } from "../i18n";
import { notify, run } from "../toast";

// Tableau familial : ce que la famille écrit et que le cadre affiche (voir utils/home_board.py)
interface Word { id: string; text: string; who: string; date: string }
interface Capsule { id: string; text: string | null; who: string; opens: string; written: string; opened: boolean }
interface State { words: Word[]; capsules: Capsule[]; menus: { week: string; days: string[] }[] }
const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const state = ref<State | null>(null);
const week = ref(0);
const busy = ref(false);
const word = reactive({ text: "", who: "", date: today });
const capsule = reactive({ text: "", who: "", date: "" });

const long = (day: string) => new Date(`${day}T12:00`).toLocaleDateString(currentLang(), { day: "numeric", month: "long", year: "numeric" });
const dayName = (i: number) => new Date(2024, 0, 1 + i).toLocaleDateString(currentLang(), { weekday: "long" });  // le 1er janvier 2024 est un lundi
const menu = computed(() => state.value!.menus[week.value]);

onMounted(async () => {
  try { state.value = await get<State>("/api/family_board"); } catch (e) { notify((e as Error).message, true); }
});

async function send(body: Record<string, unknown>) {
  busy.value = true;
  const done = await run(() => post<State & { success: boolean; message?: string }>("/api/family_board", body));
  busy.value = false;
  if (!done) return false;
  // garder le menu en cours de saisie quand on enregistre autre chose
  state.value = { words: done.words, capsules: done.capsules, menus: state.value!.menus };
  return true;
}

async function addWord() {
  if (await send({ kind: "words", ...word })) Object.assign(word, { text: "", date: today });
}
async function addCapsule() {
  if (await send({ kind: "capsules", ...capsule })) Object.assign(capsule, { text: "", date: "" });
}
function removeCapsule(c: Capsule) {
  if (c.opened || window.confirm(t("Supprimer cette capsule sans l'avoir ouverte ?"))) send({ kind: "capsules", delete: c.id });
}
</script>

<template>
  <div v-if="!state" class="card"><div class="skeleton" style="height: 320px"></div></div>
  <template v-else>
    <section class="card">
      <div class="card-head"><h2><i class="fas fa-utensils"></i>{{ t("Menu de la semaine") }}</h2>
        <div class="tabs">
          <button v-for="(label, i) in [t('Cette semaine'), t('La suivante')]" :key="i" type="button" class="btn small" :class="{ primary: week === i }" :aria-pressed="week === i" @click="week = i">{{ label }}</button>
        </div></div>
      <form class="menu" @submit.prevent="send({ kind: 'menus', week: menu.week, days: menu.days })">
        <label v-for="(_, i) in menu.days" :key="i"><span>{{ dayName(i) }}</span><input v-model="menu.days[i]" type="text" maxlength="120"></label>
        <button class="btn primary" type="submit" :disabled="busy"><i class="fas fa-check"></i> {{ t("Enregistrer") }}</button>
      </form>
    </section>

    <section class="card">
      <div class="card-head"><h2><i class="fas fa-quote-left"></i>{{ t("Mots d'enfants") }}</h2></div>
      <form class="write" @submit.prevent="addWord">
        <textarea v-model="word.text" rows="2" maxlength="240" required :placeholder="t('Ex : « Maman, c\'est quand hier ? »')" :aria-label="t('Mot d\'enfant')"></textarea>
        <div class="row"><input v-model="word.who" type="text" maxlength="40" :placeholder="t('Qui l\'a dit ? (avec l\'âge, si vous voulez)')" :aria-label="t('Qui l\'a dit ? (avec l\'âge, si vous voulez)')">
          <input v-model="word.date" type="date" :max="today" required :aria-label="t('Date')">
          <button class="btn primary" type="submit" :disabled="busy"><i class="fas fa-plus"></i> {{ t("Ajouter") }}</button></div>
      </form>
      <ul class="list">
        <li v-for="w in state.words" :key="w.id"><div><p>« {{ w.text }} »</p><small class="muted">{{ w.who ? `${w.who} · ` : "" }}{{ long(w.date) }}</small></div>
          <button class="btn small danger" type="button" :disabled="busy" :aria-label="t('Supprimer')" @click="send({ kind: 'words', delete: w.id })"><i class="fas fa-trash"></i></button></li>
      </ul>
    </section>

    <section class="card">
      <div class="card-head"><h2><i class="fas fa-box"></i>{{ t("Capsules temporelles") }}</h2></div>
      <p class="small muted">{{ t("Écrivez un message, choisissez le jour de l'ouverture : d'ici là, personne ne peut le relire, pas même ici.") }}</p>
      <form class="write" @submit.prevent="addCapsule">
        <textarea v-model="capsule.text" rows="4" maxlength="600" required :placeholder="t('Votre message pour plus tard')" :aria-label="t('Votre message pour plus tard')"></textarea>
        <div class="row"><input v-model="capsule.who" type="text" maxlength="40" :placeholder="t('De la part de')" :aria-label="t('De la part de')">
          <label class="when">{{ t("S'ouvre le") }} <input v-model="capsule.date" type="date" :min="today" required></label>
          <button class="btn primary" type="submit" :disabled="busy"><i class="fas fa-lock"></i> {{ t("Sceller") }}</button></div>
      </form>
      <ul class="list">
        <li v-for="c in state.capsules" :key="c.id"><div>
            <p v-if="c.opened" class="letter">{{ c.text }}</p><p v-else><i class="fas fa-lock"></i> {{ t("Scellée jusqu'au {date}", { date: long(c.opens) }) }}</p>
            <small class="muted">{{ c.who ? `${c.who} · ` : "" }}{{ t("écrite le {date}", { date: long(c.written) }) }}</small></div>
          <button class="btn small danger" type="button" :disabled="busy" :aria-label="t('Supprimer')" @click="removeCapsule(c)"><i class="fas fa-trash"></i></button></li>
      </ul>
    </section>
  </template>
</template>

<style scoped>
.card + .card { margin-top: 1rem; }
.tabs { display: flex; gap: .4rem; flex-wrap: wrap; }
.menu, .write { display: grid; gap: .6rem; }
.menu label { display: grid; grid-template-columns: 7rem 1fr; align-items: center; gap: .6rem; }
.menu span { font-weight: 600; text-transform: capitalize; }
.menu .btn { justify-self: start; }
input, textarea { font: inherit; color: var(--text); background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: .5rem .7rem; min-width: 0; width: 100%; box-sizing: border-box; }
textarea { resize: vertical; }
.row { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; }
.row input[type="text"] { flex: 1 1 12rem; }
.row input[type="date"] { width: auto; }
.when { display: flex; align-items: center; gap: .4rem; }
.list { list-style: none; padding: 0; margin: .8rem 0 0; }
.list li { display: flex; justify-content: space-between; align-items: center; gap: .8rem; padding: .6rem 0; border-top: 1px solid var(--border); }
.list p { margin: 0 0 .2rem; overflow-wrap: anywhere; }
.letter { white-space: pre-line; }
</style>
