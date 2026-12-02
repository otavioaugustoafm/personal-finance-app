import { useEffect, useState } from "react";
import { AlertTriangle, CalendarClock, Repeat, RotateCw, Sparkles, Target, TrendingDown, TrendingUp } from "lucide-react";
import { api } from "../lib/api";
import { dataHora, moeda } from "../lib/format";
import Folha from "./Folha";

interface Destaque {
  tipo: "subiu" | "caiu" | "fora_do_padrao" | "recorrente" | "projecao" | "previsao";
  titulo: string;
  detalhe: string;
  tom: "bom" | "atencao" | "neutro";
}

interface Numeros {
  em_andamento: boolean;
  dias_passados: number;
  dias_total: number;
  gasto_total: number;
  volta_para_voce: number;
  gasto_real: number;
  gasto_real_projetado: number;
  media_gasto_real_3m: number | null;
  fatura_atual: number;
  fatura_projetada: number;
  saldo_fim_projetado: number;
  meses_comparados: number;
}

interface Analise {
  periodo: string;
  criado_em: string;
  numeros: Numeros;
  texto: { resumo: string; destaques: Destaque[] };
}

interface Props {
  titulo: string; // "Novembro de 2026"
  periodo: string; // "2026-11"
  intervalos: { de: string; ate: string }[]; // [este periodo, 3 anteriores]
  onClose: () => void;
}

const ICONES = {
  subiu: TrendingUp,
  caiu: TrendingDown,
  fora_do_padrao: AlertTriangle,
  recorrente: Repeat,
  projecao: Target,
  previsao: CalendarClock,
} as const;

const COR_DO_TOM = { bom: "text-entrada", atencao: "text-aviso", neutro: "text-suave" } as const;

function erroDaApi(e: unknown): string {
  const d = (e as { response?: { data?: { detail?: unknown } }; code?: string }).response?.data?.detail;
  if (typeof d === "string") return d;
  return "Não foi possível fazer a análise agora. Tente de novo em instantes.";
}

function Linha({ rotulo, valor, destaque = false, cor = "text-texto" }: { rotulo: string; valor: string; destaque?: boolean; cor?: string }) {
  return (
    <div className={`flex items-baseline justify-between gap-3 ${destaque ? "pt-0.5" : "py-0.5 text-[15px] sm:text-sm"}`}>
      <span className="text-suave">{rotulo}</span>
      <span className={`tabular-nums ${cor} ${destaque ? "font-display text-2xl font-semibold tracking-tight" : ""}`}>{valor}</span>
    </div>
  );
}

function Numeros({ n }: { n: Numeros }) {
  const media = n.media_gasto_real_3m;
  const base = n.em_andamento ? n.gasto_real_projetado : n.gasto_real;
  const variacao = media ? Math.round(((base - media) / media) * 100) : null;
  return (
    <div className="mb-4 rounded-2xl border border-borda bg-fundo/60 p-4">
      <Linha rotulo="Seu gasto real" valor={moeda(n.gasto_real)} destaque />
      <p className="mb-2 text-xs text-apagado">
        {moeda(n.gasto_total)} de gastos, menos {moeda(n.volta_para_voce)} que voltam para você
      </p>
      {n.em_andamento && <Linha rotulo={`No ritmo atual (dia ${n.dias_passados} de ${n.dias_total})`} valor={moeda(n.gasto_real_projetado)} />}
      {media !== null && (
        <Linha
          rotulo={`Média dos ${n.meses_comparados} ${n.meses_comparados === 1 ? "mês anterior" : "meses anteriores"}`}
          valor={`${moeda(media)}${variacao !== null ? ` (${variacao > 0 ? "+" : ""}${variacao}%)` : ""}`}
          cor={variacao !== null && variacao > 10 ? "text-aviso" : "text-texto"}
        />
      )}
      <div className="my-2 border-t border-dashed border-borda-forte" />
      <Linha rotulo="Fatura até agora" valor={moeda(n.fatura_atual)} />
      {n.em_andamento && <Linha rotulo="Fatura projetada no fechamento" valor={moeda(n.fatura_projetada)} />}
      <Linha
        rotulo={n.em_andamento ? "Saldo projetado no fim, com previsões" : "Saldo no fim, com previsões"}
        valor={moeda(n.saldo_fim_projetado)}
        cor={n.saldo_fim_projetado < 0 ? "text-saida" : "text-latao"}
      />
    </div>
  );
}

export default function AnaliseModal({ titulo, periodo, intervalos, onClose }: Props) {
  const [analise, setAnalise] = useState<Analise | null | undefined>(undefined); // undefined = carregando
  const [gerando, setGerando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  useEffect(() => {
    api
      .get(`/api/v1/analises/${periodo}`)
      .then((r) => setAnalise(r.data.analise))
      .catch(() => {
        setAnalise(null);
        setErro("Não foi possível carregar a análise salva.");
      });
  }, [periodo]);

  const gerar = async () => {
    setGerando(true);
    setErro(null);
    try {
      const r = await api.post(`/api/v1/analises/${periodo}`, { intervalos }, { timeout: 35000 });
      setAnalise(r.data.analise);
    } catch (e) {
      setErro(erroDaApi(e));
    } finally {
      setGerando(false);
    }
  };

  const botao = (
    <button onClick={gerar} disabled={gerando} className={analise ? "botao-sutil w-full" : "botao-acao w-full"}>
      {gerando ? (
        <>
          <Sparkles className="h-4 w-4 animate-pulse" /> Analisando… pode levar até 30 segundos
        </>
      ) : analise ? (
        <>
          <RotateCw className="h-4 w-4" /> Analisar de novo
        </>
      ) : (
        <>
          <Sparkles className="h-4 w-4" /> Analisar este mês
        </>
      )}
    </button>
  );

  return (
    <Folha
      titulo="Análise do mês"
      subtitulo={analise ? `${titulo} · feita em ${dataHora(analise.criado_em)}` : titulo}
      onClose={onClose}
      largura="lg"
      rodape={analise !== undefined ? botao : undefined}
    >
      {erro && <div role="alert" className="mb-3 rounded-xl border border-saida/30 bg-saida/10 px-3 py-2.5 text-sm text-saida">{erro}</div>}

      {analise === undefined ? (
        <p className="py-10 text-center text-sm text-apagado">Carregando…</p>
      ) : analise === null ? (
        <div className="py-4 text-[15px] leading-relaxed text-suave sm:text-sm">
          <p>A IA compara este mês com os 3 anteriores e aponta:</p>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            <li>as categorias que mais subiram ou caíram, e quais compras puxaram;</li>
            <li>gastos fora do padrão e assinaturas que mudaram de preço;</li>
            <li>como o mês deve fechar: fatura projetada e saldo, contando suas previsões.</li>
          </ul>
          <p className="mt-3 text-xs text-apagado">
            Gastos da Mãe e Estornáveis entram como dinheiro que volta para você. Cada análise custa cerca de US$ 0,05 e fica salva.
          </p>
        </div>
      ) : (
        <>
          <Numeros n={analise.numeros} />
          {analise.texto.resumo && <p className="mb-4 text-[15px] leading-relaxed text-texto sm:text-sm">{analise.texto.resumo}</p>}
          <ul className="space-y-2">
            {analise.texto.destaques.map((d, i) => {
              const Icone = ICONES[d.tipo] ?? Sparkles;
              return (
                <li key={i} className="flex gap-3 rounded-2xl border border-borda bg-fundo/40 px-3.5 py-3">
                  <Icone className={`mt-0.5 h-4 w-4 shrink-0 ${COR_DO_TOM[d.tom] ?? "text-suave"}`} />
                  <div className="min-w-0">
                    <p className="text-[15px] font-medium text-texto sm:text-sm">{d.titulo}</p>
                    <p className="mt-0.5 text-sm leading-relaxed text-suave">{d.detalhe}</p>
                  </div>
                </li>
              );
            })}
          </ul>
        </>
      )}
    </Folha>
  );
}
