// Kano SDK adapter. install.py substitutes only the local mailbox path and policy.
const box = "__KANO_MAILBOX__";
const control = false; // INSTALL_POLICY
const str = (v, n = 96) => String(v ?? "").replace(/[\x00-\x1f]/g, " ").slice(0, n);
const mib = n => Number.isFinite(n) ? Math.round(n / 1048576) : null;
const publicApp = a => ({ id: a.id, name: str(a.name), plugin: a.pluginId, status: a.status });

function apps(api, ids) {
  const out = new Map();
  for (const id of ids) {
    if (!/^[a-zA-Z0-9_.-]{1,96}$/.test(id)) continue;
    for (const a of api.apps.list(id)) {
      if (a.pluginId === id) out.set(a.id, publicApp(a));
    }
  }
  return [...out.values()];
}

async function handle(api, msg) {
  if (api.meta.isRemoteServer()) throw Error("Local workspace required");
  const { action, app_id, target, query } = msg;
  const limit = Math.max(1, Math.min(50, Number(msg.limit) || 12));
  const offset = Math.max(0, Number(msg.offset) || 0);
  const page = rows => ({ total: rows.length, items: rows.slice(offset, offset + limit) });
  const match = name => !query || str(name, 300).toLowerCase().includes(str(query).toLowerCase());
  if (action === "status") {
    return { kano: api.meta.getKanoVersion(), plugin: api.meta.getPluginVersion(), control,
      workspace: "local", apps: apps(api, msg.plugins).length };
  }
  if (action === "hardware") {
    let s = api.system.getSnapshot();
    if (!s) { await api.system.refresh(); s = api.system.getSnapshot(); }
    if (!s || s.isRemote) throw Error("Local metrics unavailable");
    return { cpuPercent: s.cpuPercent == null ? null : Math.round(s.cpuPercent), memoryUsedMiB: mib(s.memory?.usedBytes),
      memoryTotalMiB: mib(s.memory?.totalBytes), gpus: s.gpus.map(g => ({
        name: str(g.name), usedMiB: mib(g.vramUsedBytes), totalMiB: mib(g.vramTotalBytes),
        utilizationPercent: g.utilizationPercent, temperatureC: g.temperatureC
      })) };
  }
  if (action === "downloads") {
    return page(api.downloads.list().filter(d => match(d.name)).map(d => ({
      name: str(d.name).split(/[\\/]/).pop().split("?")[0], status: d.status,
      progress: d.progress, downloadedMiB: mib(d.downloaded), totalMiB: mib(d.total)
    })));
  }
  if (action === "hardware_panel" || action === "model_market") {
    if (!control) throw Error("Bridge is read-only");
    if (action === "hardware_panel") await api.ui.openServerManager();
    else await api.models.openMarket(str(target));
    return { accepted: action };
  }
  const all = apps(api, msg.plugins);
  if (action === "apps") return page(all.filter(a => match(a.name) || match(a.plugin)));
  const app = all.find(a => a.id === app_id);
  if (!app) throw Error("Unknown app. List apps first.");
  if (action === "models") {
    const rows = await api.models.list(app.id);
    return page(rows.filter(m => match(m.name || m.file_name)).map(m => ({
      name: str(m.file_name || m.name), category: str(m.category), sizeMiB: mib(m.size)
    })));
  }
  if (!control) throw Error("Bridge is read-only");
  if (action === "open_tab") {
    if (!/^[a-zA-Z0-9_:-]{1,96}$/.test(target || "")) throw Error("Invalid tab ID");
    await api.apps.openTab(app.id, target);
  } else {
    if (!["start", "stop", "restart"].includes(action)) throw Error("Unknown action");
    if (action === "start" && !["stopped", "error"].includes(app.status)) throw Error("App is not stopped");
    if (action !== "start" && app.status !== "running") throw Error("App is not running");
    if (action !== "start" && msg.confirm !== true) throw Error("Confirmation required");
    await api.apps[action](app.id);
  }
  return { accepted: action, id: app.id, status: apps(api, msg.plugins).find(a => a.id === app.id)?.status };
}

export default {
  activate(api) {
    if (api.meta.isRemoteServer()) return;
    const request = box + "/request.json";
    const reply = box + "/reply.json";
    let active = true, last = "", timer;
    async function tick() {
      try {
        if (!active || api.meta.isRemoteServer() || !(await api.fs.exists(request))) return;
        const raw = await api.fs.readFile(request);
        if (raw.length > 32768) return;
        const msg = JSON.parse(raw);
        const id = msg.id;
        if (!/^[a-f0-9]{32}$/.test(id) || id === last || !Number.isFinite(msg.expires) ||
            Date.now() > msg.expires || msg.expires > Date.now() + 20000) return;
        last = id;
        if (!active || api.meta.isRemoteServer()) return;
        // Persist claim before dispatch so a plugin reload cannot repeat a pending action.
        const claim = box + "/claimed.txt";
        if (await api.fs.exists(claim) && (await api.fs.readFile(claim)).trim() === id) return;
        await api.fs.writeFile(claim, id);
        if (!active || Date.now() > msg.expires) return;
        let result;
        try { result = { id, ok: true, value: await handle(api, msg) }; }
        catch (e) {
          const reason = str(e?.message || e, 160);
          api.logger.warn("Kano MCP: " + reason);
          result = { id, ok: false, error: reason };
        }
        if (active && !api.meta.isRemoteServer()) await api.fs.writeFile(reply, JSON.stringify(result));
      } catch (e) {
        api.logger.warn("Kano MCP mailbox: " + str(e?.message, 120));
      } finally {
        if (active) timer = setTimeout(tick, 1000);
      }
    }
    api.onDispose(() => { active = false; clearTimeout(timer); });
    timer = setTimeout(tick, 250);
  }
};
