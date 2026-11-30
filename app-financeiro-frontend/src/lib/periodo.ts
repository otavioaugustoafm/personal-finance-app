import { diaMes } from "./format";

/**
 * "Mes" do painel = periodo da fatura: vai do dia seguinte ao fechamento anterior ate o fechamento deste periodo.
 * O fechamento de cada periodo pode ser definido no painel (fica salvo na API). Sem definicao, vale o padrao:
 * fecha no dia anterior a DIA_INICIO_PERIODO (com 27: novembro = 27/10 a 26/11).
 * O padrao pode ser trocado com VITE_DIA_INICIO_PERIODO (1 a 28) no Amplify. Com 1, volta ao mes do calendario.
 */
function lerDiaInicio(): number {
  const bruto = Number(import.meta.env.VITE_DIA_INICIO_PERIODO ?? 27);
  return Number.isInteger(bruto) && bruto >= 1 && bruto <= 28 ? bruto : 27;
}

export const DIA_INICIO_PERIODO = lerDiaInicio();

export interface Periodo {
  ano: number;
  mes: number; // 1 a 12: o mes que da nome ao periodo (em qual mes ele TERMINA)
}

/** chave do periodo ("2026-11") -> data de fechamento definida por voce ("2026-11-30") */
export type Fechamentos = Record<string, string>;

const dois = (n: number) => String(n).padStart(2, "0");
const iso = (d: Date) => `${d.getFullYear()}-${dois(d.getMonth() + 1)}-${dois(d.getDate())}`;
const deIso = (s: string) => {
  const [a, m, d] = s.split("-").map(Number);
  return new Date(a, m - 1, d);
};

/** "2026-11": identifica o periodo (o mes em que ele TERMINA) nas previsoes e fechamentos salvos na API. */
export function chaveDoPeriodo({ ano, mes }: Periodo): string {
  return `${ano}-${dois(mes)}`;
}

export function somarMeses({ ano, mes }: Periodo, delta: number): Periodo {
  const d = new Date(ano, mes - 1 + delta, 1);
  return { ano: d.getFullYear(), mes: d.getMonth() + 1 };
}

/** Fechamento que o periodo teria sem nenhuma definicao sua. */
export function fechamentoPadrao({ ano, mes }: Periodo, diaInicio = DIA_INICIO_PERIODO): string {
  return diaInicio === 1 ? iso(new Date(ano, mes, 0)) : iso(new Date(ano, mes - 1, diaInicio - 1));
}

/** Ultimo dia do periodo: o que voce definiu, ou o padrao. */
export function fechamentoDoPeriodo(p: Periodo, fechamentos: Fechamentos = {}): string {
  return fechamentos[chaveDoPeriodo(p)] ?? fechamentoPadrao(p);
}

export function intervaloDoPeriodo(p: Periodo, fechamentos: Fechamentos = {}): { de: string; ate: string } {
  const anterior = deIso(fechamentoDoPeriodo(somarMeses(p, -1), fechamentos));
  anterior.setDate(anterior.getDate() + 1); // comeca no dia seguinte ao fechamento anterior
  return { de: iso(anterior), ate: fechamentoDoPeriodo(p, fechamentos) };
}

/** Periodo em que "hoje" cai, respeitando os fechamentos definidos. */
export function periodoDeHoje(hoje: Date, fechamentos: Fechamentos = {}): Periodo {
  const dia = iso(hoje);
  let p: Periodo = { ano: hoje.getFullYear(), mes: hoje.getMonth() + 1 };
  // o periodo certo e no maximo um mes antes ou depois do mes do calendario
  for (let i = 0; i < 3; i++) {
    const { de, ate } = intervaloDoPeriodo(p, fechamentos);
    if (dia > ate) p = somarMeses(p, 1);
    else if (dia < de) p = somarMeses(p, -1);
    else break;
  }
  return p;
}

/**
 * Faixa em que o fechamento deste periodo pode cair sem embaralhar os vizinhos:
 * depois do fechamento anterior e antes do seguinte (e dentro do que a API aceita: dia 15 do mes anterior ao do seguinte).
 */
export function limitesDoFechamento(p: Periodo, fechamentos: Fechamentos = {}): { min: string; max: string } {
  const anterior = deIso(fechamentoDoPeriodo(somarMeses(p, -1), fechamentos));
  anterior.setDate(anterior.getDate() + 1);
  const seguinte = deIso(fechamentoDoPeriodo(somarMeses(p, 1), fechamentos));
  seguinte.setDate(seguinte.getDate() - 1);
  const apiMin = iso(new Date(p.ano, p.mes - 2, 15));
  const apiMax = iso(new Date(p.ano, p.mes, 15));
  const min = iso(anterior) > apiMin ? iso(anterior) : apiMin;
  const max = iso(seguinte) < apiMax ? iso(seguinte) : apiMax;
  return { min, max };
}

/** "27/10 a 26/11" */
export function rotuloDoIntervalo(de: string, ate: string): string {
  return `${diaMes(de)} a ${diaMes(ate)}`;
}
