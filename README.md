# Essensplaner für Home Assistant

Verbindet Home Assistant mit der Familien-App **Essen- und Einkaufsplaner** (Firebase).

- `todo.essensplaner_einkaufsliste` – die Einkaufsliste der App, in beide Richtungen (anlegen, abhaken, ändern, löschen; auch per Sprachbefehl, z. B. „2 Liter Milch“)
- `calendar.essensplaner_essensplan` – der Wochenplan der App als Ganztagstermine
- Optional **Cookidoo**: Einkaufsliste und Speiseplan der Cookidoo-Integration werden in die App übernommen; Abhaken in der App hakt auch in Cookidoo ab.

## Installation
1. HACS → ⋮ → Benutzerdefinierte Repositories → `https://github.com/Leo54210/essensplaner-ha`, Typ *Integration*
2. „Essensplaner“ herunterladen, Home Assistant neu starten
3. Einstellungen → Geräte & Dienste → Integration hinzufügen → **Essensplaner**
4. Mit dem App-Konto für Home Assistant anmelden (Rolle *Bearbeiter*). Das Passwort wird nicht gespeichert, nur ein Anmelde-Token.

Die Cookidoo-Entitäten werden automatisch erkannt; ändern unter *Konfigurieren*.
