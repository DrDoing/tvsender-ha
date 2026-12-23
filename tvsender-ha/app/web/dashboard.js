"use strict";

let sensorenHA = [];
const vorlagen = {
  karten: "Temperaturen rund ums Haus", linien: "Temperaturverlauf",
  wetter: "Wetter am Haus", prognose: "Vorhersage",
  leistung: "Energiefluss jetzt", energie: "Energiefluss heute",
  timescale: "TimescaleDB – Energie und Klima"
};
const timescaleReihen = {
  energie:"Energie – Leistung", netzenergie:"Energie – Netzbilanz",
  pv:"PV – Stringleistungen", pv_spannung:"PV – Stringspannungen",
  pv_ertrag:"PV – Ertrag", pv_mppt_ertrag:"PV – Ertrag je MPPT",
  batterie:"Batterie – Ladeherkunft", batterie_leistung:"Batterie – Leistung",
  batterie_soc:"Batterie – Ladezustand", batterie_energie:"Batterie – Energiedurchsatz",
  batterie_temperatur:"Batterie – Temperatur", waermepumpe:"Wärmepumpe – Leistung",
  waermepumpe_energie:"Wärmepumpe – Verbrauch", temperatur:"Temperaturverläufe"
};
const attribut = s => esc(s).replaceAll('"', "&quot;");

function sensorWaehlen(titel, filter, setzen, belegt = []) {
  const dialog = $("sensorDialog"), suche = $("sucheHA"), listeHA = $("treffer");
  $("suchTitel").textContent = titel;
  $("suchEnde").onclick = () => dialog.close();
  suche.value = "";
  const benutzt = new Set([...belegt, ...["oben", "unten"].flatMap(k => werteLesen(k).map(w => w[1]))]);
  for (const d of Object.values(liste.dashboards || {})) {
    benutzt.add(d.temperatur); benutzt.add(d.wetter);
    d.sensoren.forEach(s => { benutzt.add(s.id); benutzt.add(s.feuchte); });
  }
  function zeigen() {
    const teile = suche.value.toLowerCase().trim().split(/\s+/);
    const treffer = sensorenHA.filter(x => filter(x) && teile.every(t =>
      [x.name, x.id, x.einheit].join(" ").toLowerCase().includes(t)));
    listeHA.innerHTML = treffer.map((x, i) => `<button class="wahl" data-n="${i}">
      <b>${esc(x.wert)} ${esc(x.einheit)}</b>${esc(x.name)}
      <small>${esc(x.id)}${benutzt.has(x.id) ? " · bereits verwendet" : ""}</small></button>`).join("") ||
      "Keine passenden Entitäten gefunden.";
    listeHA.scrollTop = 0;
    listeHA.onclick = ev => {
      const knopf = ev.target.closest("button");
      if (knopf) { dialog.close(); setzen(treffer[Number(knopf.dataset.n)]); }
    };
  }
  suche.oninput = zeigen;
  zeigen(); dialog.showModal(); suche.focus();
  entitaetenLaden().then(() => { if (dialog.open && suche.oninput === zeigen) zeigen(); }).catch(() => {});
}

function designZeigen(host, werte = {}, lokal = false) {
  function feld(name, key, auswahl, standard) {
    return `<label class="feld">${name}<select data-design="${key}">
      ${optionen(lokal ? {"":"Vom Thema", ...auswahl} : auswahl, werte[key] ?? (lokal ? "" : standard))}</select></label>`;
  }
  host.innerHTML = feld("Anordnung", "layout", {breit:"Studio · breit", rechts:"Seitlich rechts"}, "breit") +
    feld("Flächenstil", "stil", {studio:"Studio klassisch", glas:"Glas bisher", eis:"Eisglas hell", frost:"Frostglas dunkel"}, "frost") +
    feld("Titelposition", "position", {kopf:"Kopfzeile", innen:"In der Fläche"}, "kopf") +
    `<label class="feld">${lokal ? '<span><input type="checkbox" class="eigen"> Eigene Unschärfe</span>' : "Standard-Unschärfe"}
     <span><input type="range" min="0" max="42" value="${Number(werte.unschaerfe ?? 18)}"><output></output></span></label>`;
  const eigen = host.querySelector(".eigen"), regler = host.querySelector("[type=range]");
  if (eigen) eigen.checked = werte.unschaerfe != null;
  host.oninput = () => {
    regler.disabled = !!eigen && !eigen.checked;
    host.querySelector("output").value = regler.disabled ? "Vom Thema" : regler.value;
  };
  host.oninput();
}

function designLesen(host) {
  const d = {};
  for (const feld of host.querySelectorAll("[data-design]")) if (feld.value) d[feld.dataset.design] = feld.value;
  const r = host.querySelector("[type=range]");
  if (!r.disabled) d.unschaerfe = Number(r.value);
  return d;
}

function dashboardAuswahl(feld, id) {
  feld.replaceChildren(new Option("Dashboard auswählen …", ""));
  for (const [key, d] of Object.entries(liste.dashboards || {})) feld.add(new Option(d.name, key));
  if (id && !liste.dashboards?.[id]) feld.add(new Option("Dashboard fehlt", id));
  feld.value = id || "";
}

function dashboardFelder(z, e) {
  const host = document.createElement("div");
  host.className = "dashboardFelder ablaufgruppe";
  host.innerHTML = `<div class="ablauffelder"><label class="feld">Meine Dashboards<select class="dashboardId"></select></label>
    <button class="dbNeu">Aus Vorlage</button><button class="dbEdit">Bearbeiten</button>
    <label class="feld">Überschrift<input class="dbTitel" maxlength="80" placeholder="Dashboard-Name"></label></div>
    <p class="leise">Änderungen am Dashboard gelten für alle Verwendungen. Die folgenden Einstellungen gelten nur hier.</p>
    <div class="ablauffelder dbDesign"></div>`;
  z.querySelector(".ablaufinhalt").append(host);
  const feld = host.querySelector(".dashboardId");
  dashboardAuswahl(feld, e.id);
  host.querySelector(".dbTitel").value = e.titel || "";
  designZeigen(host.querySelector(".dbDesign"), e.design, true);
  host.querySelector(".dbNeu").onclick = () => dashboardEditor(null, feld);
  host.querySelector(".dbEdit").onclick = () => dashboardEditor(feld.value, feld);
}

function dashboardLesen(z) {
  const wert = k => z.querySelector("." + k).value;
  return {typ:"dashboard", id:wert("dashboardId"), dauer:Number(wert("dauer")), titel:wert("dbTitel"),
          design:designLesen(z.querySelector(".dbDesign"))};
}

function bibliothekZeigen() {
  const host = $("bibliothek");
  host.replaceChildren();
  for (const [id, d] of Object.entries(liste.dashboards || {})) {
    const themen = liste.themen.filter(t => t.ablauf.some(e => e.typ === "dashboard" && e.id === id));
    const zeile = document.createElement("div");
    zeile.className = "dreihe ablaufgruppe";
    zeile.innerHTML = `<div class="flex"><strong>${esc(d.name)}</strong><div class="leise">${vorlagen[d.vorlage]} ·
      ${esc(themen.map(t => t.name).join(", ") || "Noch in keinem Thema")}</div></div>`;
    function knopf(text, aktion, gesperrt = false) {
      const b = document.createElement("button");
      b.textContent = text; b.onclick = aktion; b.disabled = gesperrt;
      zeile.append(b);
    }
    knopf("Bearbeiten", () => dashboardEditor(id));
    knopf("Kopie anlegen", () => dashboardEditor(null, null, d));
    if (d.vorlage === "karten") knopf("Als Verlauf", () => dashboardEditor(null, null,
      {...d, vorlage:"linien", stunden:d.stunden || 24, name:vorlagen.linien}, true));
    knopf("In Ablauf", () => {
      if (!offen) return alert("Bitte zuerst ein Thema zum Bearbeiten öffnen.");
      const karte = ablaufZeile({typ:"dashboard", id, dauer:20}, true);
      vorschauWaehlen(karte); markieren(); karte.scrollIntoView({block:"center"});
    });
    knopf("Löschen", async () => {
      if (offen && ablaufLesen().some(e => e.typ === "dashboard" && e.id === id)) return alert("Im Entwurf noch verwendet.");
      if (!confirm(d.name + " löschen?")) return;
      try { await post("verwaltung/themen/dashboard", {id, loeschen:true}); await themenLaden(); }
      catch (err) { alert(err.message); }
    }, !!themen.length);
    host.append(zeile);
  }
  if (!host.children.length) host.textContent = "Eine Vorlage wählen, Sensoren zuordnen und das Dashboard im Themenablauf verwenden.";
  for (const feld of document.querySelectorAll(".dashboardId")) {
    dashboardAuswahl(feld, feld.value); feld.closest(".ablauf").kameraInfo();
  }
}

function dashboardEditor(id, feld, kopie, alsVerlauf = false) {
  const dialog = $("dashboardDialog");
  const original = liste.dashboards?.[id] || kopie;
  if (!original) id = null;
  let d = original ? JSON.parse(JSON.stringify(original)) : null;
  if (kopie && !alsVerlauf) d.name = ("Kopie von " + d.name).slice(0, 80);
  let bildURL, generation = 0;
  function freigeben() {
    generation++;
    if (bildURL) URL.revokeObjectURL(bildURL);
    bildURL = null;
  }
  dialog.onclose = freigeben;
  function anzeigen() {
    freigeben();
    dialog.innerHTML = `<div class="dreihe"><h2>${d ? vorlagen[d.vorlage] : "Aus Vorlage"}</h2><button id="dbZu">Schließen</button></div>`;
    $("dbZu").onclick = () => dialog.close();
    if (!d) {
      for (const [vorlage, name] of Object.entries(vorlagen)) {
        const b = document.createElement("button");
        b.className = "wahl"; b.textContent = name;
        b.onclick = () => {
          d = {vorlage, name, sensoren:[], stunden:24, feuchte:true, zeitraum:"6h", zusatz:"precipitation"};
          if (vorlage === "timescale") Object.assign(d, {messreihe:"energie", zeitraum:"24h"});
          anzeigen();
        };
        dialog.append(b);
      }
      return;
    }
    const typ = d.vorlage, karten = typ === "karten", linien = typ === "linien";
    const klima = karten || linien, fluss = ["energie", "leistung"].includes(typ);
    const max = klima ? 8 : fluss ? 16 : typ === "wetter" ? 6 : 0;
    const benutzt = [d.temperatur, d.wetter, ...d.sensoren.flatMap(s => [s.id, s.feuchte])];
    const sensor = x => x.id.startsWith("sensor.");
    const temp = x => sensor(x) && x.einheit === "°C";
    const passend = klima ? temp : fluss ? x => sensor(x) &&
      (typ === "energie" ? ["kWh", "Wh"] : ["W", "kW"]).includes(x.einheit) : sensor;
    const auswahl = (key, text, werte) => `<label class="flex">${text}<select data-key="${key}">${optionen(werte, String(d[key]))}</select></label>`;
    const check = (key, text, obj) => `<label><span><input type="checkbox" data-key="${key}" ${obj[key] ? "checked" : ""}> ${text}</span></label>`;
    let settings = "";
    if (typ === "timescale") {
      settings = auswahl("messreihe", "Messwerte", timescaleReihen) +
        auswahl("zeitraum", "Zeitraum", {"24h":"24 Stunden","7d":"7 Tage","30d":"30 Tage","12m":"12 Monate","5y":"5 Jahre"});
    } else if (klima) {
      settings = auswahl("stunden", "Verlauf", {...(karten ? {0:"Aus"} : {}), 6:"6 Stunden", 24:"24 Stunden"});
      if (karten) settings += check("feuchte", "Luftfeuchte", d) + check("sortiert", "Nach Temperatur", d);
    } else if (fluss) {
      settings = `<p>${typ === "energie" ? "Tagesänderung der Zähler (Wh / kWh)" : "Aktuelle Leistung (W / kW)"} · Positive Einzelwerte wählen. Summenzähler und enthaltene Teilzähler nicht zusammen verwenden. Rest enthält Messabweichungen und Verluste.</p>`;
    } else {
      settings = `<button id="wetterQuelle">Wetter · ${esc(namen[d.wetter] || d.wetter || "Wählen")}</button>` +
        (typ === "wetter" ? `<button id="tempQuelle">Temperatur · ${esc(namen[d.temperatur] || d.temperatur || "Wählen")}</button>` : "") +
        auswahl("zeitraum", "Vorhersage", {"6h":"6 Stunden","6d":"6 Folgetage", ...(typ === "wetter" ? {aus:"Aus"} :
          {"12h":"12 Stunden · alle 2 h","24h":"24 Stunden · alle 4 h","3d":"3 Folgetage","7d":"7 Tage ab heute"})}) +
        auswahl("zusatz", "Zusatzwert", {precipitation:"Niederschlag",wind_speed:"Wind",wind_gust_speed:"Böen"});
    }
    dialog.insertAdjacentHTML("beforeend", `<div class="dreihe"><label class="flex">Dashboard-Name<input data-key="name" maxlength="80" value="${attribut(d.name)}"></label>${settings}</div>
      <div id="messstellen"></div>
      <div class="dreihe" id="dbPlus"></div>
      <p class="leise">${id ? "Speichern ändert alle Verwendungen dieses Dashboards." : "Die Konfiguration wird in Meine Dashboards gespeichert."}</p>
      <div class="dreihe"><button id="dbSpeichern">Dashboard speichern</button><button id="dbTest">TV-Vorschau</button>
      <span class="flex" role="status" id="dbStatus"></span></div><img id="dbBild" hidden alt="Dashboard-Vorschau">`);
    function binden(host, obj) {
      for (const f of host.querySelectorAll("[data-key]")) f.oninput = () => {
        obj[f.dataset.key] = f.type === "checkbox" ? f.checked : f.dataset.key === "stunden" ? Number(f.value) : f.value;
        $("dbBild").hidden = true; generation++;
      };
    }
    binden(dialog, d);
    if ($("wetterQuelle")) $("wetterQuelle").onclick = () => sensorWaehlen("Wetterdienst", x =>
      x.id.startsWith("weather.") && !x.id.includes("#"), x => { d.wetter = x.id; anzeigen(); }, benutzt);
    if ($("tempQuelle")) $("tempQuelle").onclick = () => sensorWaehlen("Haupttemperatur", temp,
      x => { d.temperatur = x.id; anzeigen(); }, benutzt);
    d.sensoren.forEach((s, i) => {
      const row = document.createElement("div");
      row.className = "dreihe ablaufgruppe";
      row.innerHTML = `<button class="flex quelle">${fluss ? (s.seite === "ein" ? "Zufluss · " : "Abfluss · ") : ""}${esc(s.id)}
        <small>${esc(namen[s.id])}</small></button>
        <label class="flex">TV-Bezeichnung<input data-key="name" maxlength="60" value="${attribut(s.name)}"></label>
        ${karten ? `<button class="flex feuchte">${esc(s.feuchte || "+ Luftfeuchte")}</button>` +
          (s.feuchte ? '<button class="ohne" title="Feuchte entfernen">− %</button>' : "") : ""}
        ${linien ? check("aktiv","Anzeigen",s) + check("betont","Betonen",s) : ""}
        <div><button class="auf" ${i ? "" : "disabled"}>↑</button> <button class="ab" ${i+1 < d.sensoren.length ? "" : "disabled"}>↓</button>
        <button class="weg" title="Entfernen">×</button></div>`;
      $("messstellen").append(row);
      binden(row, s);
      const q = k => row.querySelector("." + k);
      q("quelle").onclick = () => sensorWaehlen("Sensor austauschen", passend, x => {
        if (s.name === namen[s.id]) s.name = x.name;
        s.id = x.id; anzeigen();
      }, benutzt);
      if (karten) q("feuchte").onclick = () => sensorWaehlen("Relative Luftfeuchte", x => sensor(x) && x.einheit === "%",
        x => { s.feuchte = x.id; anzeigen(); }, benutzt);
      if (q("ohne")) q("ohne").onclick = () => { delete s.feuchte; anzeigen(); };
      q("weg").onclick = () => { d.sensoren.splice(i, 1); anzeigen(); };
      for (const [key, j] of [["auf",i-1],["ab",i+1]]) q(key).onclick = () => {
        [d.sensoren[j], d.sensoren[i]] = [s, d.sensoren[j]]; anzeigen();
      };
    });
    function plus(label, seite) {
      const b = document.createElement("button");
      b.textContent = "+ " + label;
      b.onclick = () => sensorWaehlen(label, passend, x => {
        d.sensoren.push({id:x.id, name:x.name.slice(0,60), seite, aktiv:true}); anzeigen();
      }, benutzt);
      $("dbPlus").append(b);
    }
    if (d.sensoren.length < max) {
      if (fluss) { plus("Zufluss","ein"); plus("Verbraucher / Abfluss","aus"); }
      else plus("Messstelle");
    }
    $("dbSpeichern").onclick = async ev => {
      const b = ev.currentTarget;
      b.disabled = true;
      try {
        const r = await post("verwaltung/themen/dashboard", {...d, id:id || undefined});
        await themenLaden();
        if (feld) {
          feld.value = r.id;
          feld.dispatchEvent(new Event("input", {bubbles:true}));
        }
        dialog.close(); if (offen) vorschauAnfordern();
      } catch (err) { melden("dbStatus", err.message, true); b.disabled = false; }
    };
    $("dbTest").onclick = async () => {
      freigeben();
      const nr = generation, tid = offen || liste.aktiv;
      const element = feld ? dashboardLesen(feld.closest(".ablauf")) : {typ:"dashboard"};
      const thema = offen ? editorZustand() : {};
      if (offen) for (const k of ["hoehe_oben","hoehe_unten"]) thema[k] = Number(thema[k]);
      melden("dbStatus", "Vorschau wird geladen …");
      try {
        const r = await fetch(`verwaltung/themen/${tid}/vorschau.jpg`, {method:"POST",
          headers:{"Content-Type":"application/json"}, body:JSON.stringify({...thema, dashboard:d, ablauf:[element]})});
        if (!r.ok) throw new Error((await r.json()).fehler);
        const blob = await r.blob();
        if (generation !== nr) return;
        $("dbBild").src = bildURL = URL.createObjectURL(blob);
        $("dbBild").hidden = false; $("dbBild").scrollIntoView({block:"nearest"});
        melden("dbStatus", "Entwurf · " + (offen ? $("ename").value : "aktives Thema"));
      } catch (err) { if (generation === nr) melden("dbStatus", err.message, true); }
    };
  }
  anzeigen(); dialog.showModal();
}
