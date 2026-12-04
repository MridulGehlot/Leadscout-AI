import { useEffect, useState } from 'react';
import { errorMessage } from '../services/api.js';

export function useRemote(loader, key = 'initial') {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    loader().then((result) => { if (active) setData(result); })
      .catch((reason) => { if (active) setError(errorMessage(reason)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [key, version]);
  return { data, setData, error, loading, reload: () => setVersion((value) => value + 1) };
}