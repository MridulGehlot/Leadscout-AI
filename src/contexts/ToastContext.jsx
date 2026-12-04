import { createContext, useContext, useState } from 'react';
import { Check, X } from 'lucide-react';

const ToastContext = createContext(() => {});

export function ToastProvider({ children }) {
  const [toast, setToast] = useState(null);
  const notify = (message, kind = 'success') => {
    setToast({ message, kind });
    window.clearTimeout(notify.timeout);
    notify.timeout = window.setTimeout(() => setToast(null), 4200);
  };
  return (
    <ToastContext.Provider value={notify}>
      {children}
      {toast && <div role="status" className={`toast toast-${toast.kind}`}><span className="toast-icon">{toast.kind === 'error' ? <X size={16} /> : <Check size={16} />}</span>{toast.message}</div>}
    </ToastContext.Provider>
  );
}

export const useToast = () => useContext(ToastContext);