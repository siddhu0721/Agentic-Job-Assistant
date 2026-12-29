"use client";

import { useEffect, useState } from "react";

interface ResourceState<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
}

export function useResource<T>(
  loader: (signal: AbortSignal) => Promise<T>
) {
  const [state, setState] = useState<ResourceState<T>>({
    data: null,
    loading: true,
    error: null,
  });

  const [version, setVersion] = useState(0);

  useEffect(() => {
    const controller = new AbortController();

    loader(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setState({
            data,
            loading: false,
            error: null,
          });
        }
      })
      .catch((error) => {
        if (!controller.signal.aborted) {
          setState({
            data: null,
            loading: false,
            error:
              error instanceof Error
                ? error.message
                : "Something went wrong",
          });
        }
      });

    return () => controller.abort();

  }, [loader, version]);


  function refresh() {
    setState((previous) => ({
      ...previous,
      loading: true,
      error: null,
    }));

    setVersion((previous) => previous + 1);
  }


  return {
    ...state,
    refresh,
  };
}