interface ErrorStateProps {
  message: string;
  className?: string;
}

export function ErrorState({ message, className = "" }: ErrorStateProps) {
  return (
    <div className={`rounded-md bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-700 ${className}`}>
      {message}
    </div>
  );
}

