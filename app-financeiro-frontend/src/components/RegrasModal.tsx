import { useEffect, useState } from "react";
import { Pause, Play, Plus, Trash2, Wand2 } from "lucide-react";
import { api } from "../lib/api";
import { lerValorBR, moeda } from "../lib/format";
import type { Categoria, Direcao, Regra } from "../lib/types";
import Folha from "./Folha";

interface Props {
  categorias: Categoria[];
  onClose: () => void;
  /** chamado depois de aplicar as regras, para a lista de transacoes recarregar */
  onAplicou: () => void;
}

type ModoValor = "QUALQUER" | "EXATO" | "FAIXA";

const num = (v: string | number | null) => (v === null ? null : Number(v));

function erroDaApi(e: unknown, padrao: string): string {
  const d = (e as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg).replace(/^Value error, /, "");
  return padrao;
}

/** "valor R$ 24,90 ou R$ 39,90 · sem EATS" */
function condicoes(r: Regra): string {
  const partes: string[] = [];
  if (r.valores_exatos?.length) partes.push(`valor ${r.valores_exatos.map((v) => moeda(Number(v))).join(" ou ")}`);
  const min = num(r.valor_min), max = num(r.valor_max);
  if (min !== null && max !== null) partes.push(`de ${moeda(min)} a ${moeda(max)}`);
  else if (min !== null) partes.push(`a partir de ${moeda(min)}`);
  else if (max !== null) partes.push(`até ${moeda(max)}`);
  if (r.excecao) partes.push(`menos se tiver "${r.excecao}"`);
  return partes.join(" · ");
}

function LinhaRegra({ r, onMudar, onExcluir }: { r: Regra; onMudar: (m: Partial<Regra>) => void; onExcluir: () => void }) {
  const [confirmando, setConfirmando] = useState(false);
  const extra = condicoes(r);
  return (
    <li className={`px-3 py-3 ${r.ativa ? "" : "opacity-50"}`}>
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
            <span className="break-all text-[15px] font-medium text-texto sm:text-sm">
              {r.comeca_com && <span className="font-normal text-apagado">começa com </span>}
              {r.texto}
            </span>
            {extra && <span className="text-xs text-suave">{extra}</span>}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
            <span className="flex items-center gap-1.5 text-suave">
              <span className="h-2 w-2 rounded-full" style={{ backgroundColor: r.categoria_cor ?? "#6f8f91" }} />
              {r.categoria_nome}
            </span>
            <button
              onClick={() => onMudar({ certeza: !r.certeza })}
              title="Tocar alterna entre certeza (aplica direto) e provável (aplica com a marca ✦ para você conferir)"
              className={`rounded-md px-1.5 py-0.5 ${r.certeza ? "bg-painel-2 text-suave" : "bg-latao/10 text-latao"}`}
            >
              {r.certeza ? "Certeza" : "✦ Provável"}
            </button>
            <span className={r.correcoes > 0 ? "text-aviso" : "text-apagado"} title="Vezes que a regra categorizou algo · vezes que você trocou depois">
              {r.aplicacoes}× aplicada{r.correcoes > 0 && ` · ${r.correcoes} ${r.correcoes === 1 ? "correção" : "correções"}`}
            </span>
          </div>
          {r.observacao && <p className="mt-1 text-xs text-apagado">{r.observacao}</p>}
        </div>
        <div className="-mr-1.5 flex shrink-0 items-center">
          <button onClick={() => onMudar({ ativa: !r.ativa })} aria-label={r.ativa ? `Pausar a regra ${r.texto}` : `Reativar a regra ${r.texto}`} title={r.ativa ? "Pausar" : "Reativar"} className="rounded-full p-2 text-apagado transition-colors hover:bg-painel-2 hover:text-texto">
            {r.ativa ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
          </button>
          {confirmando ? (
            <button onClick={onExcluir} onBlur={() => setConfirmando(false)} autoFocus className="rounded-full bg-saida/15 px-2.5 py-1.5 text-xs font-medium text-saida">
              Excluir?
            </button>
          ) : (
            <button onClick={() => setConfirmando(true)} aria-label={`Excluir a regra ${r.texto}`} title="Excluir" className="rounded-full p-2 text-apagado transition-colors hover:bg-saida/10 hover:text-saida">
              <Trash2 className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>
    </li>
  );
}

function NovaRegra({ categorias, onCriada }: { categorias: Categoria[]; onCriada: (r: Regra) => void }) {
  const [texto, setTexto] = useState("");
  const [comecaCom, setComecaCom] = useState(false);
  const [categoriaId, setCategoriaId] = useState("");
  const [certeza, setCerteza] = useState(true);
  const [modoValor, setModoValor] = useState<ModoValor>("QUALQUER");
  const [exatos, setExatos] = useState("");
  const [min, setMin] = useState("");
  const [max, setMax] = useState("");
  const [excecao, setExcecao] = useState("");
  const [observacao, setObservacao] = useState("");
  const [erro, setErro] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);

  const salvar = async (e: React.FormEvent) => {
    e.preventDefault();
    if (texto.trim().length < 2) return setErro("Digite o trecho do texto do banco (pelo menos 2 caracteres).");
    if (!categoriaId) return setErro("Escolha a categoria.");
    const corpo: Record<string, unknown> = { texto: texto.trim(), comeca_com: comecaCom, categoria_id: categoriaId, certeza, excecao: excecao.trim() || null, observacao: observacao.trim() || null };
    if (modoValor === "EXATO") {
      const lista = exatos.split(/[;/]|\sou\s/).map((v) => lerValorBR(v.trim())).filter(Boolean);
      if (!lista.length) return setErro("Informe o valor exato (ex.: 24,90 ou, para mais de um, 24,90; 39,90).");
      corpo.valores_exatos = lista;
    }
    if (modoValor === "FAIXA") {
      const vMin = min.trim() ? lerValorBR(min) : null, vMax = max.trim() ? lerValorBR(max) : null;
      if (!vMin && !vMax) return setErro("Informe pelo menos um dos limites da faixa.");
      corpo.valor_min = vMin;
      corpo.valor_max = vMax;
    }
    setOcupado(true);
    try {
      const res = await api.post("/api/v1/regras", corpo);
      onCriada(res.data);
      setTexto(""); setExatos(""); setMin(""); setMax(""); setExcecao(""); setObservacao(""); setModoValor("QUALQUER");
      setErro(null);
    } catch (e2) {
      setErro(erroDaApi(e2, "Não foi possível criar a regra."));
    } finally {
      setOcupado(false);
    }
  };

  const grupos: [string, Direcao][] = [["Despesas", "SAIDA"], ["Entradas", "ENTRADA"]];
  const segmento = (ativo: boolean) => `flex-1 rounded-full px-3 py-1.5 transition-colors ${ativo ? "bg-painel-2 text-texto shadow-sm" : "text-apagado hover:text-suave"}`;

  return (
    <form onSubmit={salvar} className="space-y-2.5 rounded-2xl border border-borda bg-fundo/50 p-3">
      {erro && <div role="alert" className="rounded-xl border border-saida/30 bg-saida/10 px-3 py-2 text-sm text-saida">{erro}</div>}
      <div className="flex gap-2">
        <div className="flex shrink-0 rounded-full bg-fundo p-0.5 text-sm" role="group" aria-label="Como comparar o texto">
          <button type="button" onClick={() => setComecaCom(false)} aria-pressed={!comecaCom} className={segmento(!comecaCom)}>Contém</button>
          <button type="button" onClick={() => setComecaCom(true)} aria-pressed={comecaCom} className={segmento(comecaCom)}>Começa</button>
        </div>
        <input value={texto} onChange={(e) => setTexto(e.target.value)} placeholder="Ex.: UBER" aria-label="Texto do banco" maxLength={120} className="campo min-w-0 flex-1" />
      </div>
      <select value={categoriaId} onChange={(e) => setCategoriaId(e.target.value)} aria-label="Categoria" className="campo">
        <option value="">Categoria…</option>
        {grupos.map(([rotulo, tipo]) => (
          <optgroup key={tipo} label={rotulo}>
            {categorias.filter((c) => c.tipo === tipo).map((c) => <option key={c.id} value={c.id}>{c.nome}</option>)}
          </optgroup>
        ))}
      </select>
      <div className="flex flex-wrap gap-2 text-sm">
        <div className="flex flex-1 rounded-full bg-fundo p-0.5" role="group" aria-label="Valor">
          {(["QUALQUER", "EXATO", "FAIXA"] as const).map((m) => (
            <button key={m} type="button" onClick={() => setModoValor(m)} aria-pressed={modoValor === m} className={segmento(modoValor === m)}>
              {m === "QUALQUER" ? "Qualquer" : m === "EXATO" ? "Exato" : "Faixa"}
            </button>
          ))}
        </div>
        <div className="flex flex-1 rounded-full bg-fundo p-0.5" role="group" aria-label="Tipo da regra">
          <button type="button" onClick={() => setCerteza(true)} aria-pressed={certeza} className={segmento(certeza)}>Certeza</button>
          <button type="button" onClick={() => setCerteza(false)} aria-pressed={!certeza} className={segmento(!certeza)}>✦ Provável</button>
        </div>
      </div>
      {modoValor === "EXATO" && <input value={exatos} onChange={(e) => setExatos(e.target.value)} placeholder="Ex.: 24,90; 39,90" aria-label="Valores exatos" inputMode="decimal" className="campo" />}
      {modoValor === "FAIXA" && (
        <div className="flex items-center gap-2">
          <input value={min} onChange={(e) => setMin(e.target.value)} placeholder="De" aria-label="Valor mínimo" inputMode="decimal" className="campo" />
          <span className="text-apagado">a</span>
          <input value={max} onChange={(e) => setMax(e.target.value)} placeholder="Até" aria-label="Valor máximo" inputMode="decimal" className="campo" />
        </div>
      )}
      <div className="flex gap-2">
        <input value={excecao} onChange={(e) => setExcecao(e.target.value)} placeholder="Exceto se tiver…" aria-label="Exceção" maxLength={120} className="campo min-w-0 flex-1" />
        <input value={observacao} onChange={(e) => setObservacao(e.target.value)} placeholder="Observação" aria-label="Observação" maxLength={200} className="campo min-w-0 flex-1" />
      </div>
      <button type="submit" disabled={ocupado} className="botao-acao w-full"><Plus className="h-4 w-4" /> {ocupado ? "Criando…" : "Criar regra"}</button>
    </form>
  );
}

export default function RegrasModal({ categorias, onClose, onAplicou }: Props) {
  const [regras, setRegras] = useState<Regra[] | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [criando, setCriando] = useState(false);
  const [aviso, setAviso] = useState<string | null>(null);
  const [aplicando, setAplicando] = useState(false);

  useEffect(() => {
    api.get("/api/v1/regras").then((r) => setRegras(r.data.regras)).catch(() => setErro("Não foi possível carregar as regras."));
  }, []);

  const mudar = async (r: Regra, m: Partial<Regra>) => {
    setRegras((lista) => lista && lista.map((x) => (x.id === r.id ? { ...x, ...m } : x)));
    try {
      await api.patch(`/api/v1/regras/${r.id}`, m);
    } catch {
      setRegras((lista) => lista && lista.map((x) => (x.id === r.id ? r : x)));
      setErro("Não foi possível salvar a alteração.");
    }
  };

  const excluir = async (r: Regra) => {
    try {
      await api.delete(`/api/v1/regras/${r.id}`);
      setRegras((lista) => lista && lista.filter((x) => x.id !== r.id));
    } catch {
      setErro("Não foi possível excluir a regra.");
    }
  };

  const aplicar = async () => {
    setAplicando(true);
    try {
      const { data } = await api.post("/api/v1/regras/aplicar");
      const feitas = data.por_regra + data.por_historico;
      setAviso(feitas ? `${feitas} ${feitas === 1 ? "transação categorizada" : "transações categorizadas"} (${data.por_regra} por regra, ${data.por_historico} pelo histórico).` : "Nenhuma transação sem categoria bateu com as regras ou o histórico.");
      if (feitas) onAplicou();
      api.get("/api/v1/regras").then((r) => setRegras(r.data.regras)).catch(() => undefined);
    } catch {
      setErro("Não foi possível aplicar as regras agora.");
    } finally {
      setAplicando(false);
    }
  };

  const grupos: [string, Direcao][] = [["Despesas", "SAIDA"], ["Entradas", "ENTRADA"]];

  return (
    <Folha
      titulo="Regras"
      subtitulo="Comparadas com o texto original do banco, sem diferença de maiúsculas"
      onClose={onClose}
      largura="lg"
      rodape={
        <div className="space-y-2">
          {aviso && <p className="text-sm text-suave">{aviso}</p>}
          <button onClick={aplicar} disabled={aplicando} className="botao-sutil w-full">
            <Wand2 className="h-4 w-4" /> {aplicando ? "Aplicando…" : "Aplicar nas sem categoria"}
          </button>
        </div>
      }
    >
      {erro && <div role="alert" className="mb-3 rounded-xl border border-saida/30 bg-saida/10 px-3 py-2.5 text-sm text-saida">{erro}</div>}

      <div className="mb-4">
        {criando ? (
          <NovaRegra categorias={categorias} onCriada={(r) => { setRegras((lista) => [...(lista ?? []), r]); setCriando(false); }} />
        ) : (
          <button onClick={() => setCriando(true)} className="botao-sutil w-full"><Plus className="h-4 w-4" /> Nova regra</button>
        )}
      </div>

      {regras === null ? (
        <p className="py-8 text-center text-sm text-apagado">Carregando…</p>
      ) : regras.length === 0 ? (
        <p className="rounded-2xl border border-dashed border-borda py-8 text-center text-sm text-apagado">Nenhuma regra ainda. Crie a primeira acima.</p>
      ) : (
        grupos.map(([titulo, tipo]) => {
          const lista = regras.filter((r) => r.categoria_tipo === tipo);
          return lista.length ? (
            <div key={tipo} className="mb-4 last:mb-0">
              <h3 className="mb-1.5 px-1 text-sm font-medium text-suave">{titulo} <span className="font-normal text-apagado">{lista.length}</span></h3>
              <ul className="divide-y divide-borda/70 rounded-2xl border border-borda">
                {lista.map((r) => <LinhaRegra key={r.id} r={r} onMudar={(m) => mudar(r, m)} onExcluir={() => excluir(r)} />)}
              </ul>
            </div>
          ) : null;
        })
      )}
    </Folha>
  );
}
