"""Konstanten für die Essensplaner-Integration."""
from datetime import timedelta

DOMAIN = "essensplaner"

# Öffentliche Firebase-Konfiguration der App (kein Geheimnis)
API_KEY = "AIzaSyCkKibW-KdRT2l18X3hGmJ1YsoESRlLXaY"
PROJEKT = "essensplaner-9d16e"
BUCKET = "essensplaner-9d16e.firebasestorage.app"

CONF_EMAIL = "email"
CONF_REFRESH = "refresh_token"
CONF_UID = "uid"
CONF_COOKIDOO_TODO = "cookidoo_todo"
CONF_COOKIDOO_KALENDER = "cookidoo_kalender"

INTERVALL = timedelta(seconds=10)
COOKIDOO_JEDE_N = 3          # Cookidoo-Einkaufsliste alle 3 Durchläufe (30 s)
COOKIDOO_PLAN_JEDE_N = 30    # Cookidoo-Speiseplan alle 30 Durchläufe (5 min)

QUELLE_COOKIDOO = {"id": "cookidoo", "titel": "Cookidoo"}
CONF_COOKIDOO_REZEPTE = "cookidoo_rezepte"
COOKIDOO_REZEPTE_ALLE = timedelta(hours=12)
CONF_COOKIDOO_ABONNIERT = "cookidoo_abonniert"
CONF_COOKIDOO_AUFRAEUMEN = "cookidoo_aufraeumen"
CONF_MONITORING = "monitoring_dienstkonto"  # JSON-Schlüssel eines Google-Dienstkontos mit Rolle „Monitoring-Betrachter“
