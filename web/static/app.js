// Extrator PJe — comportamentos da interface (sem script inline: CSP 'self').
document.addEventListener("click", async (evento) => {
  const botao = evento.target.closest("[data-copiar]");
  if (!botao) return;
  const alvo = document.querySelector(botao.dataset.copiar);
  if (!alvo) return;
  const original = botao.textContent;
  try {
    await navigator.clipboard.writeText(alvo.innerText);
    botao.textContent = "Copiado";
  } catch {
    botao.textContent = "Não foi possível copiar";
  }
  setTimeout(() => { botao.textContent = original; }, 2000);
});

// Andamento de uma extração: consulta /tarefa/<id>/estado e atualiza a tela.
(function acompanhar() {
  const painel = document.getElementById("andamento");
  if (!painel) return;
  const campo = (nome) => painel.querySelector(`[data-campo="${nome}"]`);
  const titulos = {
    na_fila: "Na fila: começa quando a extração anterior terminar.",
    executando: "Extraindo…",
    concluida: "Concluída.",
    cancelada: "Cancelada.",
    erro: "Não foi possível concluir a extração.",
  };
  let anterior = painel.dataset.estado;
  if (!["na_fila", "executando"].includes(anterior)) return;

  async function consultar() {
    let d;
    try {
      const r = await fetch(painel.dataset.estadoUrl, { headers: { Accept: "application/json" } });
      if (!r.ok) throw new Error(r.status);
      d = await r.json();
    } catch {
      setTimeout(consultar, 3000);
      return;
    }
    campo("titulo").textContent = titulos[d.estado] || d.estado;
    campo("barra").value = d.percentual;
    campo("descricao").textContent = d.descricao;
    if (d.estado === "concluida" && d.extracao) {
      window.location.assign(painel.dataset.extracaoUrl.replace("__ID__", encodeURIComponent(d.extracao)));
      return;
    }
    if (d.estado !== anterior && !["na_fila", "executando"].includes(d.estado)) {
      window.location.reload();  // erro ou cancelada: a página do servidor mostra os detalhes
      return;
    }
    anterior = d.estado;
    setTimeout(consultar, 1500);
  }
  setTimeout(consultar, 1000);
})();
