import { useMemo, useState } from "react";
import { Download, Share2 } from "lucide-react";
import type { InfoCategoria } from "../lib/calculos";
import { moeda } from "../lib/format";
import type { Transacao } from "../lib/types";
import Folha from "./Folha";

interface Props {
  selecionadas: Transacao[]; // as marcadas na lista (pode ser vazio)
  visiveis: Transacao[]; // todas que os filtros atuais mostram
  mapaCategorias: Map<string, InfoCategoria>;
  nomePeriodo: string; // "Novembro de 2026"
  rotuloPeriodo: string; // "27/10 a 30/11"
  onClose: () => void;
}

type Escopo = "SELECIONADAS" | "VISIVEIS";

/** "Gastos da Mãe - novembro de 2026" quando tudo é de uma categoria; senão "Gastos - novembro de 2026". */
function tituloSugerido(lista: Transacao[], mapa: Map<string, InfoCategoria>, nomePeriodo: string): string {
  const cats = new Set(lista.map((t) => t.categoria_id));
  const mes = nomePeriodo.toLocaleLowerCase("pt-BR");
  if (cats.size === 1) {
    const id = [...cats][0];
    const nome = id ? mapa.get(id)?.nome : null;
    if (nome) return `${nome} - ${mes}`;
  }
  const soEntradas = lista.length > 0 && lista.every((t) => t.direcao === "ENTRADA");
  return `${soEntradas ? "Entradas" : "Gastos"} - ${mes}`;
}

function nomeDoArquivo(titulo: string): string {
  const base = titulo
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-zA-Z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
    .toLowerCase();
  return `${base || "relatorio"}.pdf`;
}

export default function ExportarModal({ selecionadas, visiveis, mapaCategorias, nomePeriodo, rotuloPeriodo, onClose }: Props) {
  const [escopo, setEscopo] = useState<Escopo>(selecionadas.length > 0 ? "SELECIONADAS" : "VISIVEIS");
  const lista = escopo === "SELECIONADAS" ? selecionadas : visiveis;
  const sugestao = useMemo(() => tituloSugerido(lista, mapaCategorias, nomePeriodo), [lista, mapaCategorias, nomePeriodo]);
  const [tituloEditado, setTituloEditado] = useState<string | null>(null);
  const titulo = tituloEditado ?? sugestao;
  const [detalhar, setDetalhar] = useState(true);
  const [gerando, setGerando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  const total = lista.reduce((s, t) => s + (t.direcao === "SAIDA" ? t.valor : 0), 0);
  const podeCompartilhar = typeof navigator !== "undefined" && "canShare" in navigator;

  const gerar = async (modo: "baixar" | "compartilhar") => {
    if (!lista.length) return setErro("Nenhum lançamento para exportar.");
    setGerando(true);
    setErro(null);
    try {
      const { gerarRelatorioPdf } = await import("../lib/relatorioPdf");
      const blob = await gerarRelatorioPdf(lista, mapaCategorias, { titulo: titulo.trim() || sugestao, subtitulo: `Período ${rotuloPeriodo}`, detalhar });
      const nome = nomeDoArquivo(titulo);
      const arquivo = new File([blob], nome, { type: "application/pdf" });
      if (modo === "compartilhar" && navigator.canShare?.({ files: [arquivo] })) {
        try {
          await navigator.share({ files: [arquivo], title: titulo });
        } catch (e) {
          if ((e as Error).name !== "AbortError") throw e; // fechar a janela de compartilhar não é erro
        }
      } else {
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = nome;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 30_000);
      }
    } catch {
      setErro("Não foi possível gerar o PDF. Tente de novo.");
    } finally {
      setGerando(false);
    }
  };

  const segmento = (ativo: boolean) => `flex-1 rounded-full px-3 py-2 transition-colors disabled:opacity-40 ${ativo ? "bg-painel-2 text-texto shadow-sm" : "text-apagado hover:text-suave"}`;

  return (
    <Folha
      titulo="Exportar PDF"
      subtitulo={nomePeriodo}
      onClose={onClose}
      rodape={
        <div className="flex gap-2">
          {podeCompartilhar && (
            <button onClick={() => gerar("compartilhar")} disabled={gerando || !lista.length} className="botao-acao flex-1">
              <Share2 className="h-4 w-4" /> {gerando ? "Gerando…" : "Compartilhar"}
            </button>
          )}
          <button onClick={() => gerar("baixar")} disabled={gerando || !lista.length} className={podeCompartilhar ? "botao-sutil flex-1" : "botao-acao flex-1"}>
            <Download className="h-4 w-4" /> {gerando && !podeCompartilhar ? "Gerando…" : "Baixar"}
          </button>
        </div>
      }
    >
      {erro && <div role="alert" className="mb-3 rounded-xl border border-saida/30 bg-saida/10 px-3 py-2.5 text-sm text-saida">{erro}</div>}

      <p className="mb-1.5 text-sm text-suave">O que exportar</p>
      <div className="mb-4 flex rounded-full bg-fundo p-0.5 text-sm" role="group" aria-label="O que exportar">
        <button onClick={() => setEscopo("SELECIONADAS")} disabled={!selecionadas.length} aria-pressed={escopo === "SELECIONADAS"} className={segmento(escopo === "SELECIONADAS")}>
          Selecionadas ({selecionadas.length})
        </button>
        <button onClick={() => setEscopo("VISIVEIS")} aria-pressed={escopo === "VISIVEIS"} className={segmento(escopo === "VISIVEIS")}>
          Com os filtros ({visiveis.length})
        </button>
      </div>

      <label htmlFor="titulo-pdf" className="mb-1.5 block text-sm text-suave">Título do relatório</label>
      <input id="titulo-pdf" value={titulo} onChange={(e) => setTituloEditado(e.target.value)} maxLength={80} className="campo mb-4" />

      <label className="mb-4 flex items-start gap-3 rounded-xl border border-borda bg-fundo/60 px-3.5 py-3 text-sm text-texto">
        <input type="checkbox" checked={detalhar} onChange={(e) => setDetalhar(e.target.checked)} className="mt-0.5 shrink-0" />
        <span>
          Mostrar os lançamentos um a um
          <span className="block text-xs text-apagado">Sem isso, o PDF fica só com os totais e o consolidado por nome.</span>
        </span>
      </label>

      <div className="rounded-2xl border border-borda bg-fundo/60 p-4 text-sm text-suave">
        <p>
          {lista.length} {lista.length === 1 ? "lançamento" : "lançamentos"}
          {total > 0 && <> · {moeda(total)} em saídas</>}
        </p>
        <p className="mt-1 text-xs text-apagado">
          Organizado por categoria. Lançamentos com o mesmo nome (por exemplo, vários "Novela") aparecem somados no consolidado.
        </p>
      </div>
    </Folha>
  );
}
