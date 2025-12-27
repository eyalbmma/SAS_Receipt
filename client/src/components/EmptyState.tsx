interface EmptyStateProps {
  message?: string;
}

export function EmptyState({ message = "No receipts yet. Upload your first receipt to see the magic ✨" }: EmptyStateProps) {
  return (
    <div className="text-center py-12 bg-white rounded-xl shadow-sm">
      <p className="text-slate-500">{message}</p>
    </div>
  );
}

