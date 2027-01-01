// Plan de l'interface : mêmes rubriques que l'interface classique. Une page déjà refaite a une `route` ;
// les autres ouvrent la rubrique correspondante de l'interface classique (en attendant d'être refaites).
import { t } from "./i18n";

export interface NavItem {
  label: () => string;
  icon: string;
  tab: string;
  route?: string;
  admin?: boolean;
  pi?: boolean;  // seulement sur le Raspberry Pi (masqué dans l'édition ordinateur)
}

export interface NavGroup {
  key: string;
  label: () => string;
  icon: string;
  items: NavItem[];
}

export const groups: NavGroup[] = [
  { key: "accueil", label: () => t("Accueil"), icon: "fa-home", items: [
    { label: () => t("Accueil"), icon: "fa-home", tab: "tab-accueil", route: "/" },
    { label: () => t("Nouveautés"), icon: "fa-gift", tab: "tab-nouveautes", route: "/nouveautes" },
  ] },
  { key: "photos", label: () => t("Photos"), icon: "fa-images", items: [
    { label: () => t("Importer"), icon: "fa-file-import", tab: "tab-actions", route: "/importer" },
    { label: () => t("Suivi des envois"), icon: "fa-upload", tab: "tab-actions", route: "/envois" },
    { label: () => t("Sources"), icon: "fa-folder-open", tab: "tab-sources", route: "/sources" },
    { label: () => t("Préparation des médias"), icon: "fa-cogs", tab: "tab-preparation", route: "/preparation" },
    { label: () => t("Bibliothèque"), icon: "fa-th", tab: "tab-apercu", route: "/bibliotheque" },
    { label: () => t("À suivre"), icon: "fa-stream", tab: "tab-queue", route: "/a-suivre" },
    { label: () => t("Playlists"), icon: "fa-list-ul", tab: "tab-playlists", route: "/playlists" },
    { label: () => t("Favoris"), icon: "fa-star", tab: "tab-favoris", route: "/favoris" },
    { label: () => t("Prénoms"), icon: "fa-user-tag", tab: "tab-prenoms", route: "/prenoms" },
    { label: () => t("Carte"), icon: "fa-globe-europe", tab: "tab-carte", route: "/carte" },
    { label: () => t("Messages"), icon: "fa-comment-alt", tab: "tab-messages", route: "/messages" },
  ] },
  { key: "ecran", label: () => t("Écran"), icon: "fa-desktop", items: [
    { label: () => t("Dispositions"), icon: "fa-th-large", tab: "tab-dispositions", route: "/dispositions" },
    { label: () => t("Affichage"), icon: "fa-desktop", tab: "tab-affichage", route: "/affichage" },
    { label: () => t("Surprises"), icon: "fa-magic", tab: "tab-surprises", route: "/surprises" },
    { label: () => t("Tableau familial"), icon: "fa-clipboard-list", tab: "tab-tableau", route: "/tableau-familial" },
    { label: () => t("Horloge & météo"), icon: "fa-clock", tab: "tab-heure", route: "/horloge-meteo" },
    { label: () => t("Infos des photos"), icon: "fa-info-circle", tab: "tab-metadata", route: "/infos-photos" },
    { label: () => t("Légendes"), icon: "fa-closed-captioning", tab: "tab-legendes", route: "/legendes" },
    { label: () => t("Son"), icon: "fa-music", tab: "tab-son", route: "/son" },
  ] },
  { key: "partage", label: () => t("Partage"), icon: "fa-user-friends", items: [
    { label: () => t("Invités"), icon: "fa-qrcode", tab: "tab-invites", route: "/invites" },
    { label: () => t("À valider"), icon: "fa-check-circle", tab: "tab-validation", route: "/a-valider" },
    { label: () => t("Telegram"), icon: "fa-paper-plane", tab: "tab-telegram", route: "/telegram" },
  ] },
  { key: "jeux", label: () => t("Jeux"), icon: "fa-dice", items: [
    { label: () => t("Jeux de famille"), icon: "fa-dice", tab: "tab-jeux", route: "/jeux" },
  ] },
  { key: "systeme", label: () => t("Système"), icon: "fa-cog", items: [
    { label: () => t("Comptes"), icon: "fa-users", tab: "tab-comptes", route: "/comptes" },
    { label: () => t("Notifications"), icon: "fa-bell", tab: "tab-notifications", admin: true, route: "/notifications" },
    { label: () => t("Maintenance"), icon: "fa-tools", tab: "tab-maintenance", admin: true, route: "/maintenance" },
    { label: () => t("Réseau"), icon: "fa-wifi", tab: "tab-network", admin: true, route: "/reseau", pi: true },
    { label: () => t("Commande vocale"), icon: "fa-microphone-alt", tab: "tab-vocal", route: "/commande-vocale", pi: true },
    { label: () => t("Statistiques"), icon: "fa-chart-bar", tab: "tab-stats", admin: true, route: "/statistiques" },
    { label: () => t("Journaux"), icon: "fa-file-alt", tab: "tab-logs", admin: true, route: "/journaux" },
  ] },
];

/** Rubrique de l'interface classique → page refaite (pour les liens « à corriger » de l'état du cadre). */
export function routeForTab(tab: string): string | undefined {
  for (const group of groups) {
    const item = group.items.find((i) => i.tab === tab);
    if (item) return item.route;
  }
  return undefined;
}
