const workspace = "https://universities.cowork.ru/workspaces/b0e065d1-8181-4f61-ad36-064b1759a91c";
const jobs = new Map();

chrome.runtime.onConnect.addListener(port => {
  if (port.sender.url.split("#")[0] !== "http://127.0.0.1:8765/" || port.name !== "review") return;
  let tabId;
  let closed = false;
  let started = false;
  port.onDisconnect.addListener(() => {
    closed = true;
    jobs.delete(tabId);
  });
  port.onMessage.addListener(async message => {
    if (message.type !== "start" || started || closed) return;
    started = true;
    try {
      const tab = await chrome.tabs.create({url: workspace + "?tab=new-task", active: false});
      tabId = tab.id;
      if (!closed) jobs.set(tabId, {port, message});
    } catch {
      if (!closed) port.postMessage({error: "Chrome не открыл GigaCowork."});
    }
  });
});

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  const job = jobs.get(sender.tab?.id);
  if (!job || sender.frameId !== 0 || !sender.url) return;
  const current = new URL(sender.url);
  const page = current.origin + current.pathname;
  if (page !== workspace && page !== workspace + "/" && !page.startsWith(workspace + "/sessions/")) return;
  if (message.type === "ready") {
    if (!job.message) return respond({type: "observe"});
    if (page.startsWith(workspace + "/sessions/") || current.searchParams.get("tab") !== "new-task") return;
    respond(job.message);
    job.message = null;
  } else {
    const session = message.session?.startsWith(workspace + "/sessions/") ? message.session : sender.url;
    if (message.content || message.error) jobs.delete(sender.tab.id);
    job.port.postMessage({...message, session});
    respond(true);
  }
});
chrome.tabs.onRemoved.addListener(id => {
  jobs.get(id)?.port.postMessage({error: "Вкладка GigaCowork закрыта."});
  jobs.delete(id);
});
