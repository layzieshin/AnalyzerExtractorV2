const labels:Record<string,string>={...{"validation_missing": "Nicht validiert", "validation_ambiguous": "Validierung mehrdeutig",
            "validation_binding_mismatch": "Validierung gehört zu anderem Ergebnisstand", "result_choice_pending": "Ergebnisauswahl offen",
            "result_incomplete": "Ergebnis unvollständig", "result_unreadable": "Ergebnis unlesbar", "measurement_date_invalid": "Messdatum klären",
            "measurement_time_missing": "Extrahierte Messzeit fehlt", "measurement_time_invalid": "Messzeit passt nicht zum festgelegten Format",
            "device_incomplete_or_inactive": "Gerät unvollständig / inaktiv", "target_conflict": "Unterschiedliche Zielwerte: Profil klären",
            "unit_conflict": "Einheitenkonflikt: Profil klären", "unit_missing": "Einheit fehlt", "analytical_run_group_missing": "Analysenlauf fehlt"},...{"sd_reference_missing": "Keine SD-Referenz", "history_insufficient": "Zu wenig Messhistorie",
            "sd_origin_unavailable": "Herkunft der SD nicht ausreichend belegt",
            "sd_unit_incompatible": "SD gehört zu einer anderen Einheit",
            "sd_parameter_incompatible": "SD gehört zu einer anderen Messwertdefinition",
            "measurement_order_ambiguous": "Messreihenfolge nicht belegt", "measurement_order_unavailable": "Messreihenfolge nicht belegt",
            "history_value_unavailable": "Nicht verwendbarer Wert unterbricht die Folge", "baseline_sd_zero": "Referenz-SD ist null",
            "baseline_insufficient": "Zu wenig eingefrorene Referenzwerte", "positive_target_required": "Positiver SOLL erforderlich",
            "classic_2sd_trigger_absent": "Aktuelles klassisches 2-SD-Prüfsignal fehlt", "eligible_values_missing": "Keine geeigneten Werte",
            "sd_or_group_incomplete": "SD oder Kontrollgruppe unvollständig", "within_run_controls_or_sd_unavailable": "Gemeinsamer Lauf oder SD nicht belegt",
            "target_or_unit_conflict": "Zielwerte oder Einheiten klären"}}
export const status:Record<string,string>={"reject": "Ablehnungsbefund", "warning": "Warnung", "unavailable": "Nicht verfügbar", "pass": "Kein Befund", "disabled": "Nicht ausgewählt", "not_triggered": "Prüfsignal fehlt"}
export const reason=(key:string)=>key==='duplicate_pending'?'Duplikat klären':labels[key]||(key?.endsWith('_invalid')?key.slice(0,-8).toUpperCase()+'-Wert klären':'Nachweis klären')
export function dateTime(value:string){
  return value?.replace(/^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}:\d{2}:\d{2}))?.*$/,(_m,y,m,d,t)=>d+'.'+m+'.'+y+(t?' '+t:''))||'–'
}
export function number(text:unknown,digits=6){
  if(text==null||text==='')return '–'
  const value=Number(text)
  return Number.isFinite(value)?value.toLocaleString('de-DE',{maximumSignificantDigits:digits,useGrouping:false}):'–'
}
