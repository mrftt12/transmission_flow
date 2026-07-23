const GOOGLE_MAPS_SCRIPT_SELECTOR = 'script[data-google-maps-loader]';
const GOOGLE_MAPS_CALLBACK = '__tflowGoogleMapsReady';
const GOOGLE_MAPS_PROMISE = '__tflowGoogleMapsPromise';
const GOOGLE_MAPS_LOAD_TIMEOUT_MS = 20_000;

interface GoogleMapsNamespace {
  importLibrary?: (library: string) => Promise<unknown>;
}

interface GoogleMapsLoaderWindow {
  google?: {
    maps?: GoogleMapsNamespace;
  };
  __tflowGoogleMapsReady?: () => void;
  __tflowGoogleMapsPromise?: Promise<void>;
}

function isReady(targetWindow: GoogleMapsLoaderWindow): boolean {
  return typeof targetWindow.google?.maps?.importLibrary === 'function';
}

export function createGoogleMapsScriptUrl(key: string): string {
  const url = new URL('https://maps.googleapis.com/maps/api/js');
  url.searchParams.set('key', key);
  url.searchParams.set('v', 'weekly');
  url.searchParams.set('loading', 'async');
  url.searchParams.set('libraries', 'geometry');
  url.searchParams.set('map_ids', '1b10a91fa2c97df36bad631b');
  url.searchParams.set('callback', GOOGLE_MAPS_CALLBACK);
  return url.toString();
}

export function loadGoogleMapsApi(
  key: string,
  targetWindow = window as unknown as GoogleMapsLoaderWindow,
  targetDocument = document,
): Promise<void> {
  if (isReady(targetWindow)) return Promise.resolve();
  if (targetWindow[GOOGLE_MAPS_PROMISE]) return targetWindow[GOOGLE_MAPS_PROMISE];

  const loadPromise = new Promise<void>((resolve, reject) => {
    let settled = false;
    let script = targetDocument.querySelector<HTMLScriptElement>(GOOGLE_MAPS_SCRIPT_SELECTOR);

    const cleanup = () => {
      clearInterval(readyInterval);
      clearTimeout(timeout);
      script?.removeEventListener('load', checkReady);
      script?.removeEventListener('error', handleError);
      if (targetWindow[GOOGLE_MAPS_CALLBACK] === checkReady) {
        delete targetWindow[GOOGLE_MAPS_CALLBACK];
      }
    };
    const finish = (error?: Error) => {
      if (settled) return;
      settled = true;
      cleanup();
      if (error) {
        delete targetWindow[GOOGLE_MAPS_PROMISE];
        reject(error);
      } else {
        resolve();
      }
    };
    const checkReady = () => {
      if (isReady(targetWindow)) finish();
    };
    const handleError = () => finish(new Error('Google Maps failed to load.'));
    const readyInterval = setInterval(checkReady, 25);
    const timeout = setTimeout(
      () => finish(new Error('Google Maps did not become ready before the timeout.')),
      GOOGLE_MAPS_LOAD_TIMEOUT_MS,
    );

    targetWindow[GOOGLE_MAPS_CALLBACK] = checkReady;

    if (!script) {
      script = targetDocument.createElement('script');
      script.dataset['googleMapsLoader'] = 'true';
      script.src = createGoogleMapsScriptUrl(key);
      script.async = true;
      targetDocument.head.appendChild(script);
    }

    script.addEventListener('load', checkReady);
    script.addEventListener('error', handleError, { once: true });
    checkReady();
  });

  targetWindow[GOOGLE_MAPS_PROMISE] = loadPromise;
  return loadPromise;
}
