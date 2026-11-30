"use strict";
const el = id => document.getElementById(id);
let contract, selected, demoTokenUrl;
const context = {produtoId: "", localId: "", destinoId: "", movimentacaoId: "", versao: 1};
const operations = [];
const resolve = object => object?.$ref ? object.$ref.split("/").slice(1).reduce((value, key) => value[key], contract) : object;

function newKey() { el("idem").value = crypto.randomUUID(); }

function exampleBody() {
  const content = selected.operation.requestBody?.content["application/json"];
  if (!content) return;
  const example = structuredClone(content.example || resolve(content.schema).example || {});
  if ("localInicialId" in example && context.localId) example.localInicialId = context.localId;
  if ("destinoId" in example && context.destinoId) example.destinoId = context.destinoId;
  if ("versaoEsperada" in example) example.versaoEsperada = context.versao;
  if ("ocorridoEm" in example) example.ocorridoEm = new Date().toISOString();
  el("body").value = JSON.stringify(example, null, 2);
}

function choose(item) {
  selected = item;
  document.querySelectorAll(".operation").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.id === item.operation.operationId)));
  el("route").textContent = `${item.method.toUpperCase()} /api/v1${item.path}`;
  el("description").textContent = item.operation.description;
  el("fields").replaceChildren();
  const parameters = (item.operation.parameters || []).map(resolve).filter(p => p.in !== "header");
  el("parameters").hidden = parameters.length === 0;
  for (const parameter of parameters) {
    const label = document.createElement("label");
    const id = `parameter-${parameter.name}`;
    label.htmlFor = id;
    label.textContent = `${parameter.name}${parameter.required ? " *" : ""} · ${parameter.in}`;
    const input = document.createElement(parameter.schema.enum ? "select" : "input");
    if (parameter.schema.enum) {
      input.add(new Option("Selecione…", ""));
      parameter.schema.enum.forEach(value => input.add(new Option(value, value)));
    } else {
      input.type = parameter.schema.type === "integer" ? "number" : "text";
      input.autocomplete = "off";
      if (parameter.schema.minimum !== undefined) input.min = parameter.schema.minimum;
      if (parameter.schema.maximum !== undefined) input.max = parameter.schema.maximum;
    }
    input.id = id;
    input.name = parameter.name;
    input.required = Boolean(parameter.required);
    input.value = (parameter.in === "path" ? context[parameter.name] : parameter.schema.default) ?? "";
    input.title = parameter.description || parameter.name;
    el("fields").append(label, input);
  }
  el("write-fields").hidden = !item.operation.requestBody;
  if (item.operation.requestBody) { newKey(); exampleBody(); }
}

function remember(body) {
  const resource = body.produto || body;
  if (resource.codigoRastreio) {
    context.produtoId = resource.id;
    context.versao = resource.versao;
  }
  if (resource.codigo) {
    if (!context.localId) context.localId = resource.id;
    else if (resource.id !== context.localId) context.destinoId = resource.id;
  }
  if (body.produtoId && body.sequencia) {
    context.versao = context.produtoId === body.produtoId ? Math.max(context.versao, body.sequencia) : body.sequencia;
    context.produtoId = body.produtoId;
    context.movimentacaoId = body.id;
  }
  el("context").textContent = `Produto: ${context.produtoId || "—"} · versão: ${context.versao} · local inicial: ${context.localId || "—"} · destino: ${context.destinoId || "—"}`;
}

el("request-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (!selected) return;
  el("send").disabled = true;
  el("status").textContent = "Enviando…";
  el("status").dataset.state = "";
  try {
    let path = `/api/v1${selected.path}`;
    const query = new URLSearchParams();
    for (const parameter of (selected.operation.parameters || []).map(resolve)) {
      if (parameter.in === "header") continue;
      const value = el(`parameter-${parameter.name}`).value;
      if (parameter.in === "path") path = path.replace(`{${parameter.name}}`, encodeURIComponent(value));
      else if (value !== "") query.append(parameter.name, value);
    }
    const url = path + (query.size ? `?${query}` : "");
    const headers = {"X-Correlation-Id": crypto.randomUUID()};
    const token = el("token").value.trim().replace(/^Bearer\s+/i, "");
    if (token) headers.Authorization = `Bearer ${token}`;
    const options = {method: selected.method.toUpperCase(), headers};
    if (selected.operation.requestBody) {
      JSON.parse(el("body").value);
      headers["Content-Type"] = "application/json";
      headers["Idempotency-Key"] = el("idem").value;
      options.body = el("body").value;
    }
    el("request-url").textContent = `${options.method} ${url}`;
    const started = performance.now();
    const response = await fetch(url, options);
    const text = await response.text();
    let body;
    try { body = JSON.parse(text); } catch { body = text; }
    el("status").textContent = `${response.status} · ${Math.round(performance.now() - started)} ms`;
    el("status").dataset.state = response.ok ? "success" : "error";
    el("result").textContent = typeof body === "string" ? body : JSON.stringify(body, null, 2);
    el("response-headers").textContent = [...response.headers].map(([key, value]) => `${key}: ${value}`).join("\n");
    if (response.ok && body && typeof body === "object") remember(body);
  } catch (error) {
    el("status").textContent = "Erro no cliente";
    el("status").dataset.state = "error";
    el("result").textContent = error.message;
  } finally { el("send").disabled = false; }
});

el("new-key").addEventListener("click", newKey);
el("example").addEventListener("click", exampleBody);
el("token").addEventListener("input", () => { el("auth-status").textContent = el("token").value ? "Token informado. A API verificará a assinatura e as permissões." : "Nenhum token informado."; });
el("get-token").addEventListener("click", async () => {
  el("get-token").disabled = true;
  try {
    const url = new URL(demoTokenUrl);
    url.searchParams.set("perfil", el("perfil").value);
    const response = await fetch(url);
    if (!response.ok) throw new Error(`Identidade local retornou ${response.status}.`);
    const body = await response.json();
    el("token").value = body.access_token;
    el("auth-status").textContent = `Token local ${el("perfil").value} obtido; validade de 30 minutos. A identidade de teste não deve ser publicada.`;
  } catch (error) { el("auth-status").textContent = error.message; }
  finally { el("get-token").disabled = false; }
});

async function init() {
  const [specResponse, configResponse] = await Promise.all([fetch("/openapi.json"), fetch("/config")]);
  if (!specResponse.ok || !configResponse.ok) throw new Error("Não foi possível carregar o contrato da API.");
  contract = await specResponse.json();
  demoTokenUrl = (await configResponse.json()).demoTokenUrl;
  el("demo").hidden = !demoTokenUrl;
  el("operations").replaceChildren();
  let previousTag;
  for (const [path, methods] of Object.entries(contract.paths)) {
    for (const [method, operation] of Object.entries(methods)) {
      const tag = operation.tags?.[0] || "API";
      if (tag !== previousTag) {
        const heading = document.createElement("h3");
        heading.className = "group-title";
        heading.textContent = tag;
        el("operations").append(heading);
        previousTag = tag;
      }
      const item = {path, method, operation};
      operations.push(item);
      const button = document.createElement("button");
      button.className = "operation";
      button.type = "button";
      button.dataset.id = operation.operationId;
      const verb = document.createElement("span");
      verb.className = `verb ${method}`;
      verb.textContent = method.toUpperCase();
      button.append(verb, document.createTextNode(` ${operation.summary}`));
      button.addEventListener("click", () => choose(item));
      el("operations").append(button);
    }
  }
  choose(operations[0]);
}
init().catch(error => { el("operations").textContent = error.message; });
