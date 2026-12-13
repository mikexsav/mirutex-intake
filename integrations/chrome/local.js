if (location.origin === "http://127.0.0.1:8765" && location.pathname === "/") {
  const button = document.getElementById("remote-review");
  if (button) {
    button.disabled = false;
    document.getElementById("remote-help").textContent = "PDF и DOCX будут отправлены в пространство Mirutex.";
    button.addEventListener("click", async event => {
      if (!event.isTrusted || button.disabled) return;
      const part = document.getElementById("part-name").value.trim();
      const drawing = document.getElementById("drawing-file").files[0];
      const request = document.getElementById("request-file").files[0];
      const id = crypto.randomUUID();
      const send = data => window.postMessage({channel: "mirutex-review", id, ...data}, location.origin);
      if (!/^(вал|корпус)\s*\d{1,6}$/i.test(part) || !drawing || !request ||
          !/\.pdf$/i.test(drawing.name) || !/\.docx$/i.test(request.name) ||
          [drawing, request].some(file => !file.size || file.size > 12 * 1024 * 1024)) {
        return send({error: "Укажите деталь и выберите PDF и DOCX до 12 МБ каждый."});
      }
      button.disabled = true;
      const previous = document.getElementById("session");
      previous.hidden = true;
      let port;
      try {
        port = chrome.runtime.connect({name: "review"});
      } catch {
        button.disabled = false;
        return send({error: "Обновите страницу после перезапуска расширения."});
      }
      const timer = setTimeout(() => finish({error: "Время ожидания истекло. Проверьте задачу в GigaCowork."}), 600000);
      const heartbeat = setInterval(() => {
        try { port.postMessage({type: "ping"}); }
        catch { finish({error: "Связь с расширением прервана. Обновите страницу."}); }
      }, 20000);
      let done = false;
      function finish(data) {
        if (done) return;
        done = true;
        clearTimeout(timer);
        clearInterval(heartbeat);
        try { port.disconnect(); } catch { /* Chrome already closed the channel. */ }
        button.disabled = false;
        send(data);
      }
      port.onDisconnect.addListener(() => finish({error: "Связь с расширением прервана."}));
      port.onMessage.addListener(data => data.error || data.content ? finish(data) : send(data));
      send({stage: "Открываем задачу в GigaCowork…"});
      const encode = file => new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(",")[1]);
        reader.onerror = reject;
        reader.readAsDataURL(file);
      });
      try {
        const files = await Promise.all([drawing, request].map(encode));
        if (!done) port.postMessage({type:"start", files, part});
      } catch {
        finish({error:"Не удалось передать файлы в Chrome."});
      }
    });
  }
}
