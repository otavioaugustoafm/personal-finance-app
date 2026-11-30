import { useState } from "react";
import { RotateCcw } from "lucide-react";
import { dataCompleta, diaMes, nomeDoMes } from "../lib/format";
import { chaveDoPeriodo, fechamentoPadrao, intervaloDoPeriodo, limitesDoFechamento, type Fechamentos, type Periodo } from "../lib/periodo";
import Folha from "./Folha";

interface Props {
  periodo: Periodo;
  fechamentos: Fechamentos;
  onClose: () => void;
  /** data "AAAA-MM-DD", ou null para voltar ao padrão. Devolve null se deu certo, ou a mensagem de erro. */
  onSalvar: (data: string | null) => Promise<string | null>;
}

/** Ajusta em que dia a fatura deste período fecha. O período seguinte passa a começar no dia depois. */
export default function FechamentoModal({ periodo, fechamentos, onClose, onSalvar }: Props) {
  const atual = intervaloDoPeriodo(periodo, fechamentos);
  const padrao = fechamentoPadrao(periodo);
  const personalizado = !!fechamentos[chaveDoPeriodo(periodo)];
  const { min, max } = limitesDoFechamento(periodo, fechamentos);
  const [data, setData] = useState(atual.ate);
  const [erro, setErro] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);

  // prévia ao vivo: como fica este período e o começo do próximo
  const proximoComeca = (() => {
    if (!data) return null;
    const [a, m, d] = data.split("-").map(Number);
    const dia = new Date(a, m - 1, d + 1);
    return `${String(dia.getDate()).padStart(2, "0")}/${String(dia.getMonth() + 1).padStart(2, "0")}`;
  })();

  const salvar = async (valor: string | null) => {
    if (valor !== null && (!valor || valor < min || valor > max)) {
      return setErro(`Escolha uma data entre ${diaMes(min)} e ${diaMes(max)}, para não sobrepor os meses vizinhos.`);
    }
    setOcupado(true);
    const mensagem = await onSalvar(valor);
    setOcupado(false);
    if (mensagem) setErro(mensagem);
    else onClose();
  };

  return (
    <Folha
      titulo="Fechamento da fatura"
      subtitulo={nomeDoMes(periodo.ano, periodo.mes)}
      onClose={onClose}
      rodape={
        <div className="flex gap-2">
          <button type="button" onClick={onClose} className="botao-sutil flex-1 sm:flex-none">Cancelar</button>
          <button type="button" onClick={() => salvar(data)} disabled={ocupado} className="botao-acao flex-1 sm:ml-auto sm:flex-none sm:px-6">
            {ocupado ? "Salvando…" : "Salvar"}
          </button>
        </div>
      }
    >
      <p className="mb-4 text-[15px] leading-relaxed text-suave sm:text-sm">
        Compras até o dia do fechamento contam nesta fatura. As do dia seguinte em diante vão para o próximo mês.
      </p>

      {erro && <div role="alert" className="mb-3 rounded-xl border border-saida/30 bg-saida/10 px-3 py-2.5 text-sm text-saida">{erro}</div>}

      <label htmlFor="fechamento" className="mb-1.5 block text-sm text-suave">Esta fatura fecha em</label>
      <input
        id="fechamento"
        type="date"
        value={data}
        min={min}
        max={max}
        onChange={(e) => {
          setData(e.target.value);
          setErro(null);
        }}
        className="campo"
      />

      <div className="mt-4 rounded-2xl border border-borda bg-fundo/60 p-4 text-[15px] sm:text-sm">
        <div className="flex justify-between gap-3 py-0.5">
          <span className="text-suave">Este mês</span>
          <span className="tabular-nums text-texto">{diaMes(atual.de)} a {data ? diaMes(data) : "—"}</span>
        </div>
        <div className="flex justify-between gap-3 py-0.5">
          <span className="text-suave">Próximo mês começa em</span>
          <span className="tabular-nums text-texto">{proximoComeca ?? "—"}</span>
        </div>
        <p className="mt-2 border-t border-borda pt-2 text-xs text-apagado">
          O início deste mês vem do fechamento anterior. Para mudá-lo, volte um mês e ajuste lá.
        </p>
      </div>

      {personalizado && (
        <button
          type="button"
          onClick={() => salvar(null)}
          disabled={ocupado}
          className="mt-4 flex items-center gap-1.5 text-sm text-aviso hover:text-latao-forte disabled:opacity-50"
        >
          <RotateCcw className="h-4 w-4" /> Voltar ao padrão ({dataCompleta(padrao)})
        </button>
      )}
    </Folha>
  );
}
