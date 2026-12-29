/**
 * Relatorio em PDF das transacoes escolhidas, gerado no proprio aparelho (nada sai para servidor).
 * Organizacao: resumo no topo; depois uma secao por categoria com o consolidado
 * (lancamentos de mesmo nome somados, ex.: "Novela  3x  R$ 104,70") e, se pedido, os lancamentos um a um.
 * As bibliotecas so carregam quando voce exporta, para nao pesar a abertura do app.
 */
import type { InfoCategoria } from "./calculos";
import { moeda } from "./format";
import type { Transacao } from "./types";

export interface OpcoesRelatorio {
  titulo: string;
  subtitulo: string; // ex.: "Período 27/10 a 30/11"
  detalhar: boolean; // lista os lançamentos de cada categoria
}

const ROTULO_METODO: Record<Transacao["metodo"], string> = { PIX: "PIX", DEBITO: "Débito", CREDITO: "Crédito", OUTRO: "Outro" };

// paleta impressa: fundo branco, petróleo para texto forte, latão como acento
const PETROLEO: [number, number, number] = [11, 30, 36];
const TEXTO: [number, number, number] = [34, 52, 58];
const SUAVE: [number, number, number] = [104, 124, 128];
const LINHA: [number, number, number] = [222, 229, 228];
const FUNDO_CLARO: [number, number, number] = [244, 247, 246];
const LATAO: [number, number, number] = [196, 146, 38];
const VERDE: [number, number, number] = [22, 128, 92];
const CORAL: [number, number, number] = [196, 72, 58];

function rgb(hex: string | undefined): [number, number, number] {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex ?? "");
  if (!m) return [140, 160, 160];
  const n = parseInt(m[1], 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

/** "2026-11-05" -> "05/11" */
const diaMes = (iso: string) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;

/** Helvetica do PDF só entende o alfabeto latino básico: troca o que ela não desenha. */
const limpar = (s: string) => s.replace(/[\u2212\u2013\u2014]/g, "-").replace(/[\u2018\u2019]/g, "'").replace(/[\u201c\u201d]/g, '"').replace(/[^\x20-\x7E\u00A0-\u00FF]/g, "");

/** Faz o título de cada coluna seguir o alinhamento dos valores dela (autotable só alinha o corpo). */
function alinharCabecalho(alinhamentos: Record<number, "center" | "right">) {
  return (d: { section: string; column: { index: number }; cell: { styles: { halign: string } } }) => {
    if (d.section === "head" && alinhamentos[d.column.index]) d.cell.styles.halign = alinhamentos[d.column.index];
  };
}

interface Grupo {
  nome: string;
  cor: string | undefined;
  direcao: Transacao["direcao"];
  total: number;
  itens: Transacao[];
  consolidado: { nome: string; quantidade: number; total: number }[];
}

export function agrupar(transacoes: Transacao[], mapa: Map<string, InfoCategoria>): Grupo[] {
  const grupos = new Map<string, Grupo>();
  for (const t of transacoes) {
    const chave = `${t.direcao}:${t.categoria_id ?? "sem"}`;
    const info = t.categoria_id ? mapa.get(t.categoria_id) : undefined;
    let g = grupos.get(chave);
    if (!g) {
      g = { nome: info?.nome ?? "Sem categoria", cor: info?.cor, direcao: t.direcao, total: 0, itens: [], consolidado: [] };
      grupos.set(chave, g);
    }
    g.total += t.valor;
    g.itens.push(t);
  }
  for (const g of grupos.values()) {
    // soma lançamentos com o mesmo nome (o que você deu, ou o do banco), sem diferenciar maiúsculas
    const porNome = new Map<string, { nome: string; quantidade: number; total: number }>();
    for (const t of g.itens) {
      const k = t.descricao.trim().toLocaleLowerCase("pt-BR");
      const c = porNome.get(k) ?? { nome: t.descricao.trim(), quantidade: 0, total: 0 };
      c.quantidade += 1;
      c.total += t.valor;
      porNome.set(k, c);
    }
    g.consolidado = [...porNome.values()].sort((a, b) => b.total - a.total);
    g.itens.sort((a, b) => a.data.localeCompare(b.data));
  }
  // saídas primeiro (maiores antes), depois entradas
  return [...grupos.values()].sort((a, b) => (a.direcao === b.direcao ? b.total - a.total : a.direcao === "SAIDA" ? -1 : 1));
}

export async function gerarRelatorioPdf(transacoes: Transacao[], mapa: Map<string, InfoCategoria>, opcoes: OpcoesRelatorio): Promise<Blob> {
  const [{ jsPDF }, { default: autoTable }] = await Promise.all([import("jspdf"), import("jspdf-autotable")]);
  const doc = new jsPDF({ unit: "mm", format: "a4" });
  const largura = doc.internal.pageSize.getWidth();
  const altura = doc.internal.pageSize.getHeight();
  const margem = 16;
  const util = largura - margem * 2;
  const grupos = agrupar(transacoes, mapa);
  const saidas = transacoes.filter((t) => t.direcao === "SAIDA").reduce((s, t) => s + t.valor, 0);
  const entradas = transacoes.filter((t) => t.direcao === "ENTRADA").reduce((s, t) => s + t.valor, 0);

  // ---------- cabeçalho ----------
  doc.setFillColor(...PETROLEO);
  doc.rect(0, 0, largura, 38, "F");
  doc.setFillColor(...LATAO);
  doc.rect(0, 38, largura, 1.2, "F");
  doc.setTextColor(255, 255, 255);
  doc.setFont("helvetica", "bold");
  doc.setFontSize(20);
  doc.text(limpar(opcoes.titulo), margem, 19, { maxWidth: util });
  doc.setFont("helvetica", "normal");
  doc.setFontSize(10);
  doc.setTextColor(200, 214, 212);
  const geradoEm = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" }).format(new Date());
  doc.text(limpar(`${opcoes.subtitulo}  |  ${transacoes.length} ${transacoes.length === 1 ? "lançamento" : "lançamentos"}  |  gerado em ${geradoEm}`), margem, 29);

  // ---------- resumo ----------
  let y = 48;
  const cartoes: { rotulo: string; valor: string; cor: [number, number, number] }[] = [];
  if (saidas > 0) cartoes.push({ rotulo: "Total de saídas", valor: moeda(saidas), cor: CORAL });
  if (entradas > 0) cartoes.push({ rotulo: "Total de entradas", valor: moeda(entradas), cor: VERDE });
  if (saidas > 0 && entradas > 0) cartoes.push({ rotulo: "Diferença", valor: moeda(entradas - saidas), cor: PETROLEO });
  const larguraCartao = (util - (cartoes.length - 1) * 4) / Math.max(cartoes.length, 1);
  cartoes.forEach((c, i) => {
    const x = margem + i * (larguraCartao + 4);
    doc.setFillColor(...FUNDO_CLARO);
    doc.roundedRect(x, y, larguraCartao, 20, 2.5, 2.5, "F");
    doc.setFillColor(...c.cor);
    doc.roundedRect(x, y, 1.6, 20, 0.8, 0.8, "F");
    doc.setFontSize(9);
    doc.setTextColor(...SUAVE);
    doc.text(limpar(c.rotulo), x + 6, y + 7.5);
    doc.setFont("helvetica", "bold");
    doc.setFontSize(14);
    doc.setTextColor(...c.cor);
    doc.text(limpar(c.valor), x + 6, y + 15.5);
    doc.setFont("helvetica", "normal");
  });
  y += 28;

  // ---------- resumo por categoria (uma linha cada) ----------
  if (grupos.length > 1) {
    autoTable(doc, {
      startY: y,
      margin: { left: margem, right: margem },
      head: [["Categoria", "Lançamentos", "Total"]],
      body: grupos.map((g) => [limpar(g.nome) + (g.direcao === "ENTRADA" ? "  (entrada)" : ""), String(g.itens.length), limpar(moeda(g.total))]),
      theme: "plain",
      styles: { font: "helvetica", fontSize: 9.5, textColor: TEXTO, cellPadding: { top: 2.2, bottom: 2.2, left: 3, right: 3 } },
      headStyles: { textColor: SUAVE, fontStyle: "bold", fontSize: 8.5, lineWidth: { bottom: 0.3 }, lineColor: LINHA },
      bodyStyles: { lineWidth: { bottom: 0.2 }, lineColor: LINHA },
      columnStyles: { 1: { halign: "center", cellWidth: 28 }, 2: { halign: "right", cellWidth: 38, fontStyle: "bold" } },
      didDrawCell: (d) => {
        if (d.section === "body" && d.column.index === 0) {
          doc.setFillColor(...rgb(grupos[d.row.index].cor));
          doc.circle(d.cell.x + 0.6, d.cell.y + d.cell.height / 2, 1.1, "F");
        }
      },
      didParseCell: (d) => {
        if (d.section === "body" && d.column.index === 0) d.cell.styles.cellPadding = { top: 2.2, bottom: 2.2, left: 4.5, right: 3 };
        alinharCabecalho({ 1: "center", 2: "right" })(d);
      },
    });
    y = (doc as unknown as { lastAutoTable: { finalY: number } }).lastAutoTable.finalY + 10;
  }

  // ---------- uma seção por categoria ----------
  for (const g of grupos) {
    if (y > altura - 50) {
      doc.addPage();
      y = 20;
    }
    const cor = rgb(g.cor);
    doc.setFillColor(...cor);
    doc.roundedRect(margem, y - 4.2, 3, 5.5, 1, 1, "F");
    doc.setFont("helvetica", "bold");
    doc.setFontSize(13);
    doc.setTextColor(...PETROLEO);
    doc.text(limpar(g.nome), margem + 6, y);
    doc.setFontSize(13);
    doc.setTextColor(...(g.direcao === "ENTRADA" ? VERDE : PETROLEO));
    doc.text(limpar(moeda(g.total)), largura - margem, y, { align: "right" });
    doc.setFont("helvetica", "normal");
    doc.setFontSize(9);
    doc.setTextColor(...SUAVE);
    doc.text(limpar(`${g.itens.length} ${g.itens.length === 1 ? "lançamento" : "lançamentos"}${g.direcao === "ENTRADA" ? " de entrada" : ""}`), margem + 6, y + 5);
    y += 9;

    // consolidado: nomes iguais somados
    autoTable(doc, {
      startY: y,
      margin: { left: margem, right: margem },
      head: [["Consolidado por nome", "Qtd.", "Total"]],
      body: g.consolidado.map((c) => [limpar(c.nome), `${c.quantidade}x`, limpar(moeda(c.total))]),
      theme: "plain",
      styles: { font: "helvetica", fontSize: 9.5, textColor: TEXTO, cellPadding: { top: 2, bottom: 2, left: 3, right: 3 } },
      headStyles: { fillColor: FUNDO_CLARO, textColor: SUAVE, fontStyle: "bold", fontSize: 8.5 },
      bodyStyles: { lineWidth: { bottom: 0.2 }, lineColor: LINHA },
      columnStyles: { 1: { halign: "center", cellWidth: 20 }, 2: { halign: "right", cellWidth: 38, fontStyle: "bold" } },
      didParseCell: alinharCabecalho({ 1: "center", 2: "right" }),
    });
    y = (doc as unknown as { lastAutoTable: { finalY: number } }).lastAutoTable.finalY + 4;

    if (opcoes.detalhar) {
      autoTable(doc, {
        startY: y,
        margin: { left: margem + 4, right: margem },
        head: [["Data", "Lançamento", "Forma", "Valor"]],
        body: g.itens.map((t) => {
          const parcela = t.total_parcelas && t.total_parcelas > 1 ? `  (${t.parcela_atual ?? "?"}/${t.total_parcelas})` : "";
          return [diaMes(t.data), limpar(t.descricao + parcela), ROTULO_METODO[t.metodo], limpar(moeda(t.valor))];
        }),
        theme: "plain",
        styles: { font: "helvetica", fontSize: 8.5, textColor: SUAVE, cellPadding: { top: 1.4, bottom: 1.4, left: 3, right: 3 } },
        headStyles: { textColor: SUAVE, fontStyle: "bold", fontSize: 7.5 },
        columnStyles: { 0: { cellWidth: 16 }, 2: { cellWidth: 20 }, 3: { halign: "right", cellWidth: 32, textColor: TEXTO } },
        didParseCell: alinharCabecalho({ 3: "right" }),
      });
      y = (doc as unknown as { lastAutoTable: { finalY: number } }).lastAutoTable.finalY;
    }
    y += 12;
  }

  // ---------- rodapé com paginação ----------
  const paginas = doc.getNumberOfPages();
  for (let i = 1; i <= paginas; i++) {
    doc.setPage(i);
    doc.setDrawColor(...LINHA);
    doc.setLineWidth(0.2);
    doc.line(margem, altura - 12, largura - margem, altura - 12);
    doc.setFontSize(8);
    doc.setTextColor(...SUAVE);
    doc.text("Controle Financeiro", margem, altura - 7);
    doc.text(`Página ${i} de ${paginas}`, largura - margem, altura - 7, { align: "right" });
  }

  return doc.output("blob");
}
