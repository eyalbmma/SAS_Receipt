import type { ReceiptItem } from "../types/receipt";

interface ReceiptItemsListProps {
  items: ReceiptItem[];
  currency: string | null;
}

export function ReceiptItemsList({ items, currency }: ReceiptItemsListProps) {
  if (!items || items.length === 0) {
    return null;
  }

  return (
    <div className="mt-2 border-t border-slate-200 pt-3">
      <h4 className="text-xs font-medium text-slate-600 mb-2">Items:</h4>
      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="border-b border-slate-200">
              <th className="text-left py-2 px-2 text-slate-600 font-medium">Description</th>
              <th className="text-right py-2 px-2 text-slate-600 font-medium">Qty</th>
              <th className="text-right py-2 px-2 text-slate-600 font-medium">Unit Price</th>
              <th className="text-right py-2 px-2 text-slate-600 font-medium">Line Total</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item, index) => (
              <tr key={index} className="border-b border-slate-100">
                <td className="py-2 px-2 text-slate-800">{item.description || "-"}</td>
                <td className="py-2 px-2 text-right text-slate-600">
                  {item.qty !== null ? item.qty : "-"}
                </td>
                <td className="py-2 px-2 text-right text-slate-600">
                  {item.unit_price !== null
                    ? `${item.unit_price.toFixed(2)} ${currency ?? ""}`
                    : "-"}
                </td>
                <td className="py-2 px-2 text-right text-slate-700 font-medium">
                  {item.line_total !== null
                    ? `${item.line_total.toFixed(2)} ${currency ?? ""}`
                    : "-"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

