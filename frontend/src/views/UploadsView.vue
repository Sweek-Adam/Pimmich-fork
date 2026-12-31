<script setup lang="ts">
// Suivi des envois du téléphone : ce qui part, ce qu'il reste, les échecs à relancer.
import { computed, onMounted, ref } from "vue";
import { currentLang, t } from "../i18n";
import { addFiles, clearDone, discard, done, failed, loadUploadList, queue, remaining, retry, type UploadItem } from "../uploads";

const picker = ref<HTMLInputElement | null>(null);
const current = computed(() => queue.items.find((i) => i.status === "sending"));
const waiting = computed(() => queue.items.filter((i) => i.status === "waiting"));
const retryable = computed(() => failed.value.filter((i) => !i.missing));
const missing = computed(() => failed.value.filter((i) => i.missing));
const total = computed(() => queue.items.reduce((sum, i) => sum + i.size, 0));
const sent = computed(() => queue.items.reduce((sum, i) => sum + (i.status === "done" ? i.size : i.sent), 0));
const percent = (part: number, whole: number) => (whole ? Math.floor((100 * part) / whole) : 0);
const mb = (bytes: number) => t("{n} Mo", { n: (bytes / 1048576).toLocaleString(currentLang(), { maximumFractionDigits: bytes < 10485760 ? 1 : 0 }) });

function pick(event: Event) {
  const input = event.target as HTMLInputElement;
  const list = Array.from(input.files || []);
  input.value = "";
  if (list.length) addFiles(list);
}
function remove(item: UploadItem) {
  if (window.confirm(t("Ne plus envoyer ce fichier ?"))) discard(item);
}
onMounted(loadUploadList);
</script>

<template>
  <section class="card">
    <div class="card-head"><h2><i class="fas fa-upload"></i>{{ t("Suivi des envois") }}</h2>
      <button class="btn" type="button" @click="picker?.click()"><i class="fas fa-plus"></i>{{ t("Ajouter des photos") }}</button></div>
    <input ref="picker" type="file" accept="image/*,video/*" multiple hidden @change="pick">
    <p v-if="!queue.items.length" class="muted">{{ t("Aucun envoi en cours. Tout ce qui a été choisi est arrivé sur le cadre.") }}</p>
    <template v-else>
      <div class="counts">
        <div><strong>{{ remaining.length }}</strong><span class="small muted">{{ t("à envoyer") }}</span></div>
        <div><strong>{{ done.length }}</strong><span class="small muted">{{ t("arrivés") }}</span></div>
        <div :class="{ bad: failed.length }"><strong>{{ failed.length }}</strong><span class="small muted">{{ t("en échec") }}</span></div>
      </div>
      <div class="bar"><span :style="{ width: percent(sent, total) + '%' }"></span></div>
      <p class="small">{{ percent(sent, total) }}% · {{ mb(sent) }} / {{ mb(total) }}</p>
      <p v-if="queue.running" class="small muted">{{ t("Gardez cette page ouverte jusqu'à la fin. Les photos sont préparées pour le cadre une fois toutes envoyées.") }}</p>
    </template>
  </section>

  <section v-if="failed.length" class="card">
    <div class="card-head"><h2><i class="fas fa-exclamation-triangle"></i>{{ t("En échec") }}</h2>
      <button v-if="retryable.length" class="btn primary" type="button" @click="retry(retryable)"><i class="fas fa-redo"></i>{{ t("Tout relancer") }}</button></div>
    <p class="small muted">{{ t("Cette liste est gardée dans ce navigateur : vous pouvez relancer plus tard.") }}</p>
    <div v-if="missing.length" class="alert warning"><i class="fas fa-info-circle"></i>
      <div><p class="small">{{ t("{n} fichier(s) à choisir de nouveau : le navigateur n'y a plus accès. L'envoi reprendra où il s'était arrêté.", { n: missing.length }) }}</p>
        <button class="btn" type="button" @click="picker?.click()">{{ t("Choisir les fichiers") }}</button></div></div>
    <ul class="files">
      <li v-for="i in failed" :key="i.id">
        <div class="info"><span class="name">{{ i.name }}</span><span class="small muted">{{ mb(i.size) }} · {{ i.error }}</span></div>
        <button v-if="!i.missing" class="btn" type="button" @click="retry([i])"><i class="fas fa-redo"></i>{{ t("Relancer") }}</button>
        <button class="btn icon" type="button" :title="t('Ne plus envoyer')" :aria-label="t('Ne plus envoyer')" @click="remove(i)"><i class="fas fa-times"></i></button>
      </li>
    </ul>
  </section>

  <section v-if="remaining.length" class="card">
    <div class="card-head"><h2><i class="fas fa-hourglass-half"></i>{{ t("Reste à envoyer") }}</h2></div>
    <ul class="files">
      <li v-if="current">
        <div class="info"><span class="name">{{ current.name }}</span>
          <div class="bar"><span :style="{ width: percent(current.sent, current.size) + '%' }"></span></div>
          <span class="small muted">{{ percent(current.sent, current.size) }}% · {{ mb(current.sent) }} / {{ mb(current.size) }}</span></div>
      </li>
      <li v-for="i in waiting" :key="i.id">
        <div class="info"><span class="name">{{ i.name }}</span><span class="small muted">{{ mb(i.size) }} · {{ t("En attente") }}</span></div>
        <button class="btn icon" type="button" :title="t('Ne plus envoyer')" :aria-label="t('Ne plus envoyer')" @click="remove(i)"><i class="fas fa-times"></i></button>
      </li>
    </ul>
  </section>

  <section v-if="done.length" class="card">
    <div class="card-head"><h2><i class="fas fa-check"></i>{{ t("Arrivés sur le cadre") }}</h2>
      <button class="btn" type="button" @click="clearDone">{{ t("Effacer la liste") }}</button></div>
    <ul class="files">
      <li v-for="i in done" :key="i.id"><div class="info"><span class="name">{{ i.name }}</span><span class="small muted">{{ mb(i.size) }}</span></div>
        <i class="fas fa-check ok"></i></li>
    </ul>
  </section>
</template>

<style scoped>
.counts { display: grid; grid-template-columns: repeat(3, 1fr); gap: .6rem; margin-bottom: .8rem; text-align: center; }
.counts div { display: grid; padding: .6rem; border-radius: 12px; background: var(--surface-2); }
.counts strong { font-size: 1.5rem; line-height: 1.2; }
.counts .bad strong { color: var(--danger); }
.bar { height: 10px; border-radius: 999px; background: var(--surface-2); overflow: hidden; }
.bar span { display: block; height: 100%; background: var(--accent); transition: width .3s; }
.alert { margin: .6rem 0; }
.alert .btn { margin-top: .5rem; }
.files { list-style: none; margin: .4rem 0 0; padding: 0; }
.files li { display: flex; align-items: center; gap: .6rem; padding: .6rem 0; border-top: 1px solid var(--border); }
.files li:first-child { border-top: 0; }
.info { flex: 1; min-width: 0; display: grid; gap: .25rem; }
.name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 600; }
.files .btn { flex: none; }
.ok { color: var(--ok); }
</style>
