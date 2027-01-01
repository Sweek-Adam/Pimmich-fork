<script setup lang="ts">
import { onMounted, ref } from "vue";
import SettingField from "../components/SettingField.vue";
import { post } from "../api";
import { t } from "../i18n";
import { loadSettings, loaded, setValue, values, type Field } from "../settings";
import { notify, run } from "../toast";

// Surprises : écrans et effets entre les photos. Chaque idée a son interrupteur (surprise_<nom>) et, si possible, un bouton « Voir »
interface Idea { name: string; icon: string; field: Field }
interface Group { title: () => string; icon: string; intro: () => string; show: boolean; rhythm?: Field; ideas: Idea[] }

const idea = (name: string, icon: string, label: () => string, help: () => string): Idea =>
  ({ name, icon, field: { key: `surprise_${name}`, label, help, type: "toggle" } });

const groups: Group[] = [
  { title: () => t("Écrans surprises"), icon: "fa-images", show: true,
    intro: () => t("Ils passent chacun à leur tour, entre deux photos. En activer beaucoup ne les fait pas revenir plus souvent."),
    rhythm: { key: "surprises_every_minutes", label: () => t("Un écran surprise toutes les (minutes)"), type: "number", min: 2, max: 1440 },
    ideas: [
      idea("museum", "fa-landmark", () => t("Cadre de musée"), () => t("Une photo encadrée sur un mur éclairé, avec son étiquette.")),
      idea("newspaper", "fa-newspaper", () => t("La une du journal"), () => t("Votre photo à la une de la gazette familiale, avec de faux gros titres.")),
      idea("movie", "fa-film", () => t("Affiche de film"), () => t("Une photo transformée en affiche de cinéma.")),
      idea("mosaic", "fa-th", () => t("Mosaïque géante"), () => t("Une photo dessinée avec des centaines d'autres photos.")),
      idea("colors", "fa-palette", () => t("Pêle-mêle par couleur"), () => t("Des photos réunies parce qu'elles ont la même couleur.")),
      idea("season", "fa-leaf", () => t("La même saison, d'année en année"), () => t("Vos étés, ou vos hivers, côte à côte. Il faut des photos d'au moins deux années.")),
      idea("photo_week", "fa-trophy", () => t("La photo de la semaine"), () => t("Celle qui a reçu le plus de réactions et de votes ces sept derniers jours, une fois par jour.")),
      idea("question", "fa-comments", () => t("La question du soir"), () => t("Entre 17 h 30 et 22 h : une question pour toute la famille, chacun répond depuis son téléphone et les réponses s'affichent.")),
      idea("challenge", "fa-camera", () => t("Le défi photo de la semaine"), () => t("Un nouveau thème chaque lundi. Les photos envoyées depuis les téléphones s'affichent ensemble, une fois validées.")),
      idea("timeline", "fa-stream", () => t("La frise des années"), () => t("Une photo par année, le long d'une ligne du temps.")),
      idea("story", "fa-book-open", () => t("Il était une fois"), () => t("Une journée de la famille racontée en quelques cases, comme une bande dessinée.")),
      idea("growing", "fa-seedling", () => t("Grandir"), () => t("La même personne au fil des années. Il faut la page Prénoms.")),
      idea("firsts", "fa-medal", () => t("Premières fois"), () => t("La première photo de quelqu'un, ou de deux personnes ensemble. Il faut la page Prénoms.")),
      idea("tree", "fa-sitemap", () => t("L'arbre de famille"), () => t("Les parents, les enfants et leurs visages. Indiquez les liens sur la fiche de chacun, page Prénoms.")),
    ] },
  { title: () => t("La vie de la maison"), icon: "fa-home", show: true,
    intro: () => t("Ils passent à leur heure, avec les écrans surprises. Mots d'enfants, capsules et menus s'écrivent dans la page Tableau familial."),
    ideas: [
      idea("morning", "fa-mug-hot", () => t("L'écran du matin"), () => t("Entre 6 h et 10 h : la météo, l'agenda du jour, le menu et ce qui approche.")),
      idea("menu", "fa-utensils", () => t("Le menu de la semaine"), () => t("Sur une ardoise, avec le jour entouré.")),
      idea("whoshome", "fa-house-user", () => t("Qui est à la maison"), () => t("D'après les téléphones suivis par la détection de présence, à activer dans Affichage.")),
      idea("sleeps", "fa-bed", () => t("Dodos avant la fête"), () => t("Une lune par nuit avant le prochain compte à rebours ou anniversaire.")),
      idea("kidwords", "fa-quote-left", () => t("Mots d'enfants"), () => t("Les perles de la famille, dans une bulle.")),
      idea("capsule", "fa-box", () => t("Capsule temporelle"), () => t("Un coffre fermé qui s'ouvre le jour choisi, et montre le message pendant une semaine.")),
    ] },
  { title: () => t("La découverte du jour"), icon: "fa-lightbulb", show: true,
    intro: () => t("Une à trois fois par jour chacune. L'œuvre et l'image de l'espace viennent d'internet, une fois par jour ; rien sur votre famille n'est envoyé."),
    ideas: [
      idea("almanac", "fa-calendar-day", () => t("L'éphéméride"), () => t("La page du jour : le soleil, la lune, et une photo prise à la même date une autre année.")),
      idea("word", "fa-book", () => t("Le mot du jour"), () => t("Un joli mot, sa définition et un exemple. La liste est dans le cadre.")),
      idea("artwork", "fa-palette", () => t("L'œuvre du jour"), () => t("Un tableau du musée de Cleveland, libre de droits, avec son cartel en anglais.")),
      idea("space", "fa-rocket", () => t("L'image de l'espace"), () => t("Une image de la photothèque de la NASA, avec son titre en anglais.")),
    ] },
  { title: () => t("Ambiances animées"), icon: "fa-fire", show: true,
    intro: () => t("De petites scènes qui bougent, une demi-minute environ. Elles passent à tour de rôle avec les écrans surprises, au même rythme."),
    ideas: [
      idea("aquarium", "fa-fish", () => t("Aquarium"), () => t("Des photos dans des bulles, au milieu des poissons.")),
      idea("fireplace", "fa-fire", () => t("Feu de cheminée"), () => t("Un feu qui crépite sous vos photos encadrées.")),
      idea("window", "fa-cloud-sun", () => t("Fenêtre sur un paysage"), () => t("Le paysage suit l'heure, la saison et la météo du moment.")),
      idea("stars", "fa-star", () => t("Le ciel de ce soir"), () => t("Les étoiles et les constellations au-dessus de chez vous, seulement la nuit. Il faut la ville de la météo.")),
      idea("train", "fa-train", () => t("Petit train"), () => t("Un train miniature qui transporte vos photos.")),
      idea("visualizer", "fa-music", () => t("La musique en images"), () => t("Des barres qui dansent autour d'une photo. Seulement avec une musique de fond du cadre, pas avec Spotify ni les radios.")),
      idea("duel", "fa-balance-scale", () => t("Duel de photos"), () => t("Deux photos s'affrontent, chacun vote depuis son téléphone sur la page des invités. N'importe qui peut lancer un duel depuis cette page.")),
      idea("board", "fa-pencil-alt", () => t("Dessin à plusieurs"), () => t("Un tableau commun, ouvert depuis la page des invités : chacun dessine sur son téléphone, le cadre montre tout en direct. N'apparaît jamais tout seul.")),
      idea("flipbook", "fa-film", () => t("Folioscope"), () => t("Les photos prises en rafale défilent comme un petit film.")),
      idea("then_now", "fa-history", () => t("Avant, maintenant"), () => t("Deux photos séparées par les années, et un rideau qui passe de l'une à l'autre. Avec la page Prénoms : la même personne.")),
      idea("relief", "fa-layer-group", () => t("Photo en relief"), () => t("Une ou deux personnes se détachent doucement du décor. Le contour est calculé par le cadre : il est parfois imparfait.")),
    ] },
  { title: () => t("Photos qui se dévoilent"), icon: "fa-eye", show: true,
    intro: () => t("De temps en temps, une photo arrive d'une façon inattendue au lieu de la transition habituelle."),
    rhythm: { key: "reveal_every", label: () => t("Une photo sur"), type: "number", min: 1, max: 200,
      help: () => t("Les compositions et les vidéos ne sont pas concernées.") },
    ideas: [
      idea("puzzle", "fa-puzzle-piece", () => t("Puzzle"), () => t("Les pièces arrivent et s'assemblent toutes seules.")),
      idea("polaroid", "fa-camera-retro", () => t("Polaroïd"), () => t("La photo se développe peu à peu.")),
      idea("scratch", "fa-eraser", () => t("Carte à gratter"), () => t("La photo apparaît sous le grattage.")),
      idea("painting", "fa-paint-brush", () => t("Photo peinte"), () => t("Un tableau peint coup de pinceau par coup de pinceau, qui devient la photo.")),
      idea("recolor", "fa-tint", () => t("Retour des couleurs"), () => t("La photo arrive en noir et blanc, puis ses couleurs reviennent.")),
    ] },
  { title: () => t("Ambiance"), icon: "fa-sun", show: false,
    intro: () => t("En continu, sur toutes les photos."),
    ideas: [
      idea("daylight", "fa-sun", () => t("Lumière du jour"), () => t("Des teintes un peu plus chaudes le soir, un peu plus fraîches le matin. L'heure du soleil vient de la ville de la météo.")),
      idea("backdrop", "fa-wind", () => t("Fond flou qui bouge"), () => t("Autour des photos en hauteur, le fond flou dérive lentement. Sans effet quand le zoom lent est activé.")),
      idea("pet", "fa-cat", () => t("Le chat du cadre"), () => t("Il pointe son nez en bas d'une photo sur trois environ, dort la nuit, et saute de joie dès qu'un invité envoie une réaction. Absent quand le zoom lent est activé.")),
    ] },
];

const master: Field = { key: "surprises_enabled", label: () => t("Activer les surprises"), type: "toggle",
  help: () => t("Décoché : plus aucune surprise, quels que soient les réglages ci-dessous.") };
const asking = ref("");

onMounted(() => loadSettings().catch((e) => notify((e as Error).message, true)));

function setAll(group: Group, on: boolean) {
  for (const { field } of group.ideas) if (values[field.key] !== on) setValue(field.key, on);
}

async function show(name: string) {
  asking.value = name;
  await run(() => post("/api/surprises/show", { name }));
  asking.value = "";
}
</script>

<template>
  <div v-if="!loaded" class="card"><div class="skeleton" style="height: 320px"></div></div>
  <template v-else>
    <section class="card"><SettingField :field="master" /></section>
    <section v-for="group in groups" v-show="values.surprises_enabled" :key="group.title()" class="card">
      <div class="card-head">
        <h2><i class="fas" :class="group.icon"></i>{{ group.title() }}</h2>
        <div v-if="group.ideas.length > 1" class="all">
          <button type="button" class="btn small" @click="setAll(group, true)">{{ t("Tout activer") }}</button>
          <button type="button" class="btn small" @click="setAll(group, false)">{{ t("Tout désactiver") }}</button>
        </div>
      </div>
      <p class="small muted">{{ group.intro() }}</p>
      <SettingField v-if="group.rhythm" :field="group.rhythm" />
      <div v-for="item in group.ideas" :key="item.name" class="idea">
        <i class="fas picto" :class="item.icon" aria-hidden="true"></i>
        <SettingField class="field" :field="item.field" />
        <button v-if="group.show" type="button" class="btn small" :disabled="asking === item.name" :aria-label="`${t('Voir')} : ${item.field.label()}`" @click="show(item.name)">
          <i class="fas fa-play"></i> {{ t("Voir") }}
        </button>
      </div>
    </section>
  </template>
</template>

<style scoped>
.all { display: flex; gap: .4rem; flex-wrap: wrap; }
.idea { display: flex; align-items: center; gap: .8rem; border-top: 1px solid var(--border); }
.idea .field { flex: 1; min-width: 0; border-bottom: 0; }
.picto { width: 1.4rem; text-align: center; color: var(--accent); }
</style>
