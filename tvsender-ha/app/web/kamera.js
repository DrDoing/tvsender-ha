// Ein Vorschaufoto pro geöffnetem Thema, auch bei mehreren Kameraabschnitten.
let panoramaAbruf = null;

function kameraEditor(zeile, e, container = zeile) {
  const box = document.createElement("div");
  box.className = "kameraeditor";
  box.innerHTML = `
    <label class="kameramodus">Kamera <select class="modus"><option value="nativ">Ausschnitt</option>
      <option value="panorama">Gesamtpanorama</option></select></label>
    <div class="nativ ablaufstudio"><div class="ablaufgruppen"><div class="ablaufgruppe"><h4>Kamera & Bildausschnitt</h4>
      <div class="kamoptionen">
        <label>Rahmen <select class="form"><option value="proportional">Proportional</option>
          <option value="frei">Frei</option></select></label>
        <label>Zoom <input type="range" class="zoom" min="960" max="7680" step="1" style="direction:rtl"></label>
        <output class="masse"></output>
        <button type="button" class="resetzoom">Nativ</button>
        <button type="button" class="wolken">Wolkenstreifen</button>
      </div>
      <div class="freieform" hidden>
        <label>Höhe <input type="range" min="4" max="2160" step="1" class="freihoehe"></label>
        <label>Darstellung <select class="effekt">
          <option value="transparent">Zum Hintergrund ausblenden (transparent)</option>
          <option value="ausblenden">Nach Schwarz ausblenden</option>
          <option value="spiegel">Spiegelung mit Verlauf</option>
          <option value="schwarz">Schwarzer Rand</option>
          <option value="dehnen">Auf Bildmitte dehnen</option>
        </select></label>
      </div>
      </div><div class="ablaufgruppe"><h4>Schwenk & Bewegung</h4><div class="kamoptionen">
        <label>Schwenk <select class="richtung"><option value="wechselnd">Wechselnd</option>
          <option value="links">Nach links</option><option value="rechts">Nach rechts</option>
          <option value="aus">Aus</option></select></label>
        <label>Weg <input class="weg" type="number" min="100" max="3840" step="2" > px</label>
        <label>Bewegung <select class="bewegung"><option value="sanft">Sanft</option>
          <option value="linear">Gleichmäßig</option></select></label>
        <button type="button" class="spielen">Schwenk testen</button>
      </div>
      </div></div><div class="ablaufgruppe kamera-vorschau"><h4>Vorschau des Ausschnitts</h4><div class="kamfoto" hidden><img alt="Aktuelles Panorama" draggable="false">
        <div class="kamfahrt" style="pointer-events:none"></div>
        <div class="kamrahmen">${["nw","ne","sw","se"].map(ecke => `<span class="kamgriff" data-ecke="${ecke}"></span>`).join("")}</div></div>
      <div class="kamoptionen">
        <label>Horizontal <input type="range" min="0" max="100" class="x"><output class="xwert"></output></label>
        <label>Vertikal <input type="range" min="0" max="100" class="y"><output class="ywert"></output></label>
        <button type="button" class="neu">Foto aktualisieren</button>
      </div>
      <div class="kaminfo" aria-live="polite"></div>
      <details class="kamtest"><summary>Vorschau der Bildmitte</summary>
        <canvas class="kamresultat" width="640" height="260"></canvas></details>
    </div></div>`;
  container.append(box);
  const q = name => box.querySelector("." + name);
  const foto = q("kamfoto"), rahmen = q("kamrahmen"), fahrt = q("kamfahrt");
  q("modus").value = e.typ === "kamera" ? e.ansicht || "nativ" : "nativ";
  q("richtung").value = e.richtung || "wechselnd";
  q("bewegung").value = e.bewegung || "sanft";
  q("weg").value = e.weg ?? 400;
  q("form").value = e.form || "proportional";
  q("effekt").value = e.effekt || "transparent";
  q("zoom").max = Math.max(7680, e.breite ?? 0);
  q("freihoehe").max = Math.max(2160, e.hoehe ?? 0);
  q("zoom").value = e.breite ?? 3840;
  q("freihoehe").value = e.hoehe ?? 2160 - beschnitt;
  q("x").step = q("y").step = "0.01";
  q("x").value = e.x ?? 50;
  q("y").value = e.y ?? 50;
  zeile.kameraLesen = () => ({
    ansicht: q("modus").value, richtung: q("richtung").value, bewegung: q("bewegung").value,
    form: q("form").value, effekt: q("effekt").value,
    breite: Number(q("zoom").value), hoehe: Number(q("freihoehe").value),
    weg: Number(q("weg").value), x: Number(q("x").value), y: Number(q("y").value)
  });
  let bild, geometrie, animation, griff, laden;
  const begrenzen = (x, max) => Math.min(max, Math.max(0, x));
  const img = foto.querySelector("img"), canvas = q("kamresultat");
  function vorschau(x, y, b, h, mh, k, ziel = canvas) {
    if ((ziel === canvas && (!zeile.open || !q("kamtest").open)) || !img.naturalWidth || !bild) return;
    const W = ziel.width, H = Math.max(1, Math.round(W * mh / 3840));
    if (ziel.height !== H) ziel.height = H;
    const ctx = ziel.getContext("2d");
    const transparent = k.effekt === "transparent" && k.form === "frei";
    ctx.clearRect(0, 0, W, H);
    if (!transparent) {
      ctx.fillStyle = "black";
      ctx.fillRect(0, 0, W, H);
    }
    const sx = img.naturalWidth / bild.w, sy = img.naturalHeight / bild.h;
    const frei = k.form === "frei" && k.effekt !== "dehnen";
    const bw = frei ? Math.min(W, Math.round(b * H / h)) : W;
    const bh = frei ? Math.max(1, Math.min(H, Math.round(h * W / b))) : H;
    ctx.drawImage(img, x*sx, y*sy, b*sx, h*sy, (W-bw)/2, 0, bw, bh);
    if (transparent) {
      const verlauf = ctx.createLinearGradient(0, bh * .72, 0, bh);
      verlauf.addColorStop(0, "transparent");
      verlauf.addColorStop(1, "black");
      ctx.globalCompositeOperation = "destination-out";
      ctx.fillStyle = verlauf;
      ctx.fillRect(0, bh * .72, W, H - bh * .72);
      ctx.globalCompositeOperation = "destination-over";
      hintergrundZeichnen(ctx, W, H);
      ctx.globalCompositeOperation = "source-over";
      return;
    }
    if (bh === H || k.effekt === "schwarz") return;
    if (k.effekt === "spiegel") {
      const spiegel = Math.max(bh, H-bh);
      ctx.save();
      ctx.translate(0, bh+spiegel);
      ctx.scale(1, -1);
      ctx.drawImage(ziel, 0, 0, W, bh, 0, 0, W, spiegel);
      ctx.restore();
    }
    const a = k.effekt === "spiegel" ? bh : bh*0.72;
    const ende = k.effekt === "spiegel" ? H : bh;
    const verlauf = ctx.createLinearGradient(0,a,0,ende);
    verlauf.addColorStop(0,"transparent");
    verlauf.addColorStop(1,"black");
    ctx.fillStyle = verlauf;
    ctx.fillRect(0,a,W,H-a);
  }

  function zeichne(t = 0.5) {
    const mh = 2160 - beschnitt, frei = q("form").value === "frei";
    q("freieform").hidden = !frei;
    const w = bild?.w ?? Math.max(7680, e.breite ?? 0), h = bild?.h ?? Math.max(2160, e.hoehe ?? 0);
    q("zoom").max = frei ? w : Math.floor(Math.min(w, h*3840/mh));
    q("freihoehe").max = h;
    const b = Number(q("zoom").value);
    if (!frei) q("freihoehe").value = Math.max(4, Math.round(b*mh/3840));
    const k = zeile.kameraLesen(), aus = k.richtung === "aus";
    const bh = frei ? k.hoehe : Math.max(1, Math.round(b*mh/3840));
    q("masse").textContent = b + " × " + bh + " px · " + (3840 / b).toLocaleString("de-DE", {maximumFractionDigits: 2}) + "×";
    q("modus").options[0].textContent = "Ausschnitt → 3840 × " + mh;
    q("xwert").textContent = Math.round(k.x) + " %";
    q("ywert").textContent = Math.round(k.y) + " %";
    q("spielen").disabled = true;
    zeile.kameraInfo?.();
    if (!bild) return;
    foto.hidden = !frei && (w < 3840 || h < mh);
    if (q("modus").value === "panorama" || foto.hidden) {
      if (zeile.kameraMini && img.naturalWidth && !box.hidden) {
        const mini = zeile.kameraMini, ctx = mini.getContext("2d");
        mini.height = Math.round(mini.width * img.naturalHeight / img.naturalWidth);
        ctx.drawImage(img, 0, 0, mini.width, mini.height); mini.hidden = false;
      }
      q("kaminfo").textContent = "Quelle zu klein. Der Sender zeigt das Gesamtpanorama.";
      return;
    }
    const weg = aus ? 0 : Math.min(w - b, 3840, Math.max(100, k.weg));
    const dx = w - b - weg, dy = h - bh;
    const x = Math.round(dx * k.x / 100), y = Math.round(dy * k.y / 100);
    geometrie = {dx, dy, weg, b, bh, x, y};
    q("x").disabled = dx === 0;
    q("y").disabled = dy === 0;
    q("weg").disabled = q("bewegung").disabled = aus || !weg;
    q("spielen").disabled = !weg;
    fahrt.hidden = !weg;
    const hinweis = !aus && !weg ? "Volle Breite – kein horizontaler Schwenk möglich." :
      weg ? "Schwenkbereich gestrichelt · " + weg + " px Weg." : "Schwenk aus.";
    const info = bild.zeit + " · Rahmen ziehen, an den Ecken skalieren. " + hinweis;
    if (q("kaminfo").textContent !== info) q("kaminfo").textContent = info;
    for (const el of [rahmen, fahrt]) {
      el.style.top = 100 * y / h + "%";
      el.style.left = 100 * (x + (el === rahmen ? t * weg : 0)) / w + "%";
      el.style.width = 100 * (b + (el === fahrt ? weg : 0)) / w + "%";
      el.style.height = 100 * bh / h + "%";
    }
    vorschau(x+t*weg, y, b, bh, mh, k);
    if (zeile.kameraMini && img.naturalWidth && !box.hidden) {
      vorschau(x+t*weg, y, b, bh, mh, k, zeile.kameraMini);
      zeile.kameraMini.hidden = false;
    }
  }
  img.onload = () => zeichne();
  q("kamtest").ontoggle = () => zeichne();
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
    if (!aktiv || bild) return;
    q("kaminfo").textContent = "Panorama wird geladen …";
    const abruf = panoramaAbruf ||= fetch("verwaltung/panorama", {cache: "no-store"}).then(r => r.json());
    laden = abruf;
    try {
      const daten = await abruf;
      if (laden !== abruf) return;
      if (daten.fehler) throw new Error(daten.fehler);
      bild = daten;
      foto.querySelector("img").src = "data:image/jpeg;base64," + bild.jpeg;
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
  q("resetzoom").onclick = () => {
    q("form").value = "proportional";
    q("zoom").value = 3840;
    stopp(); vorschauWaehlen(zeile); markieren();
  };
  q("wolken").onclick = () => {
    q("form").value = "frei";
    q("zoom").max = bild?.w ?? 7680;
    q("zoom").value = q("zoom").max;
    q("freihoehe").value = Math.round((bild?.h ?? 2160) / 3);
    q("y").value = 0;
    q("effekt").value = "spiegel";
    q("kamtest").open = true;
    stopp(); vorschauWaehlen(zeile); markieren();
  };
  function punkt(ev) {
    const r = foto.getBoundingClientRect();
    return [(ev.clientX - r.left)*bild.w/r.width, (ev.clientY - r.top)*bild.h/r.height];
  }
  foto.onpointerdown = ev => {
    if (!ev.isPrimary || ev.button !== 0 || !bild) return;
    stopp();
    const [px, py] = punkt(ev);
    const {x, y, b, bh, weg} = geometrie;
    const innen = rahmen.contains(ev.target);
    griff = {ecke: ev.target.dataset.ecke, px, py, b, bh,
      links: innen ? x + weg/2 : px - b/2, oben: innen ? y : py - bh/2};
    foto.setPointerCapture(ev.pointerId);
    if (!innen) foto.onpointermove(ev);
  };
  foto.onpointermove = ev => {
    if (!griff || !ev.isPrimary) return;
    const [px, py] = punkt(ev);
    const {ecke, b, bh, links, oben} = griff;
    const dx = px - griff.px, dy = py - griff.py;
    let x = links + dx, y = oben + dy;
    if (ecke) {
      const west = ecke.endsWith("w"), nord = ecke.startsWith("n");
      const w = b + (west ? -dx : dx), h = bh + (nord ? -dy : dy);
      const maxW = west ? links + b : bild.w - links;
      const maxH = nord ? oben + bh : bild.h - oben;
      if (q("form").value === "frei") {
        q("zoom").value = Math.round(Math.min(w, maxW));
        q("freihoehe").value = Math.round(Math.min(h, maxH));
      } else {
        const a = (2160 - beschnitt)/3840;
        const projiziert = (w + a*h)/(1 + a*a);
        q("zoom").value = Math.floor(Math.min(projiziert, maxW, maxH/a));
      }
      zeichne();
      x = west ? links + b - geometrie.b : links;
      y = nord ? oben + bh - geometrie.bh : oben;
    }
    const g = geometrie;
    if (g.dx) q("x").value = 100 * begrenzen(x - g.weg/2, g.dx) / g.dx;
    if (g.dy) q("y").value = 100 * begrenzen(y, g.dy) / g.dy;
    zeichne();
    vorschauWaehlen(zeile); markieren();
  };
  foto.onlostpointercapture = () => { griff = null; };
  q("spielen").onclick = () => {
    if (animation != null) return stopp();
    const k = zeile.kameraLesen(), start = performance.now();
    const dauer = Number(zeile.querySelector(".dauer").value) || 30;
    q("spielen").textContent = "Stopp";
    function schritt(jetzt) {
      if (!box.isConnected || !zeile.open || box.closest("[hidden]")) return stopp();
      let t = begrenzen((jetzt - start) / (1000 * dauer), 1);
      const fertig = t === 1;
      if (k.bewegung === "sanft") t = t * t * (3 - 2 * t);
      zeichne(k.richtung === "links" ? 1 - t : t);
      if (!fertig) animation = requestAnimationFrame(schritt);
      else { animation = null; q("spielen").textContent = "Schwenk testen"; }
    }
    animation = requestAnimationFrame(schritt);
  };
  return {zeigen, stoppen: stopp};
}
