// Ein Vorschaufoto pro geöffnetem Thema, auch bei mehreren Kameraabschnitten.
let panoramaAbruf = null;

function kameraEditor(zeile, e) {
  const box = document.createElement("div");
  box.className = "kameraeditor";
  box.innerHTML = `
    <label>Kamera <select class="modus"><option value="nativ">Nativ · 3840 × 1560</option>
      <option value="panorama">Gesamtpanorama</option></select></label>
    <div class="nativ">
      <div class="kamoptionen">
        <label>Schwenk <select class="richtung"><option value="wechselnd">Wechselnd</option>
          <option value="links">Nach links</option><option value="rechts">Nach rechts</option>
          <option value="aus">Aus</option></select></label>
        <label>Weg <input class="weg" type="number" min="100" max="3840" step="2" style="width:5em"> px</label>
        <label>Bewegung <select class="bewegung"><option value="sanft">Sanft</option>
          <option value="linear">Gleichmäßig</option></select></label>
        <button type="button" class="spielen">Schwenk testen</button>
      </div>
      <div class="kamfoto" hidden><img alt="Aktuelles Panorama" draggable="false">
        <div class="kamrahmen"></div><div class="kamfahrt" style="pointer-events:none"></div></div>
      <div class="kamoptionen">
        <label>Horizontal <input type="range" min="0" max="100" class="x"><output class="xwert"></output></label>
        <label>Vertikal <input type="range" min="0" max="100" class="y"><output class="ywert"></output></label>
        <button type="button" class="neu">Foto aktualisieren</button>
      </div>
      <div class="kaminfo" aria-live="polite"></div>
    </div>`;
  zeile.append(box);
  const q = name => box.querySelector("." + name);
  const foto = q("kamfoto"), rahmen = q("kamrahmen"), fahrt = q("kamfahrt");
  q("modus").value = e.typ === "kamera" ? e.ansicht || "nativ" : "nativ";
  q("richtung").value = e.richtung || "wechselnd";
  q("bewegung").value = e.bewegung || "sanft";
  q("weg").value = e.weg ?? 400;
  q("x").value = e.x ?? 50;
  q("y").value = e.y ?? 50;
  zeile.kameraLesen = () => ({
    ansicht: q("modus").value, richtung: q("richtung").value, bewegung: q("bewegung").value,
    weg: Number(q("weg").value), x: Number(q("x").value), y: Number(q("y").value)
  });
  let bild, geometrie, animation, griff, laden;
  const begrenzen = (x, max) => Math.min(max, Math.max(0, x));
  function zeichne(t = 0.5) {
    const k = zeile.kameraLesen(), aus = k.richtung === "aus";
    q("weg").disabled = q("bewegung").disabled = aus;
    q("xwert").textContent = k.x + " %";
    q("ywert").textContent = k.y + " %";
    q("spielen").disabled = true;
    if (!bild) return;
    const {w, h} = bild;
    const weg = aus ? 0 : Math.min(w - 3840, 3840, Math.max(100, k.weg));
    const dx = w - 3840 - weg, dy = h - 1560;
    const x = dx * k.x / 100, y = dy * k.y / 100;
    geometrie = {dx, dy, weg};
    q("x").disabled = dx === 0;
    q("y").disabled = dy === 0;
    q("spielen").disabled = !weg;
    fahrt.hidden = !weg;
    for (const el of [rahmen, fahrt]) {
      el.style.top = 100 * y / h + "%";
      el.style.left = 100 * (x + (el === rahmen ? t * weg : 0)) / w + "%";
      el.style.width = 100 * (3840 + (el === fahrt ? weg : 0)) / w + "%";
      el.style.height = 100 * 1560 / h + "%";
    }
  }
  function stopp() {
    cancelAnimationFrame(animation);
    animation = null;
    q("spielen").textContent = "Schwenk testen";
    zeichne();
  }
  async function zeigen(aktiv) {
    box.hidden = !aktiv;
    q("nativ").hidden = q("modus").value !== "nativ";
    stopp();
    if (!aktiv || q("nativ").hidden || bild) return;
    q("kaminfo").textContent = "Panorama wird geladen …";
    const abruf = panoramaAbruf ||= fetch("verwaltung/panorama", {cache: "no-store"}).then(r => r.json());
    laden = abruf;
    try {
      const daten = await abruf;
      if (laden !== abruf) return;
      if (daten.fehler) throw new Error(daten.fehler);
      if (daten.w < 3840 || daten.h < 1560) throw new Error("Quelle zu klein. Der Sender zeigt das Gesamtpanorama.");
      bild = daten;
      foto.querySelector("img").src = "data:image/jpeg;base64," + bild.jpeg;
      foto.hidden = false;
      q("kaminfo").textContent = bild.zeit + " · " + bild.w + " × " + bild.h +
        " · Weißen Rahmen ziehen oder Regler nutzen. Die gestrichelte Linie zeigt den gesamten Schwenkbereich.";
      zeichne();
    } catch (fehler) {
      if (laden === abruf) q("kaminfo").textContent = fehler.message;
    }
  }
  q("neu").onclick = () => {
    bild = panoramaAbruf = null;
    foto.hidden = true;
    zeigen(true);
  };
  box.oninput = () => stopp();
  q("modus").onchange = () => zeigen(true);
  foto.onpointerdown = ev => {
    if (!ev.isPrimary || ev.button !== 0 || !bild) return;
    stopp();
    const r = rahmen.getBoundingClientRect();
    griff = ev.target === rahmen ? [ev.clientX - r.left, ev.clientY - r.top] : [r.width / 2, r.height / 2];
    foto.setPointerCapture(ev.pointerId);
    foto.onpointermove(ev);
  };
  foto.onpointermove = ev => {
    if (!griff || !ev.isPrimary) return;
    const r = foto.getBoundingClientRect(), {dx, dy, weg} = geometrie;
    const x = (ev.clientX - r.left - griff[0]) * bild.w / r.width - weg / 2;
    const y = (ev.clientY - r.top - griff[1]) * bild.h / r.height;
    if (dx) q("x").value = Math.round(100 * begrenzen(x, dx) / dx);
    if (dy) q("y").value = Math.round(100 * begrenzen(y, dy) / dy);
    zeichne();
    markieren();
  };
  foto.onlostpointercapture = () => { griff = null; };
  q("spielen").onclick = () => {
    if (animation != null) return stopp();
    const k = zeile.kameraLesen(), start = performance.now();
    const dauer = Number(zeile.querySelector(".dauer").value) || 30;
    q("spielen").textContent = "Stopp";
    function schritt(jetzt) {
      if (!box.isConnected || box.closest("[hidden]")) return stopp();
      let t = begrenzen((jetzt - start) / (1000 * dauer), 1);
      const fertig = t === 1;
      if (k.bewegung === "sanft") t = t * t * (3 - 2 * t);
      zeichne(k.richtung === "links" ? 1 - t : t);
      if (!fertig) animation = requestAnimationFrame(schritt);
      else { animation = null; q("spielen").textContent = "Schwenk testen"; }
    }
    animation = requestAnimationFrame(schritt);
  };
  return {zeigen};
}
