import { createGoogleMapsScriptUrl, loadGoogleMapsApi } from './google-maps-loader';

interface TestGoogleMapsWindow {
  google?: {
    maps?: {
      importLibrary?: (library: string) => Promise<unknown>;
    };
  };
  __tflowGoogleMapsReady?: () => void;
  __tflowGoogleMapsPromise?: Promise<void>;
}

describe('Google Maps loader', () => {
  let targetWindow: TestGoogleMapsWindow;
  let targetDocument: Document;

  beforeEach(() => {
    targetWindow = {};
    targetDocument = document.implementation.createHTMLDocument('maps-loader-test');
  });

  it('uses the SDK callback instead of treating the script load event as readiness', async () => {
    const promise = loadGoogleMapsApi(
      'test-browser-key',
      targetWindow,
      targetDocument,
    );
    const script = targetDocument.querySelector<HTMLScriptElement>('script[data-google-maps-loader]');

    expect(script).not.toBeNull();
    expect(new URL(script!.src).searchParams.get('callback')).toBe('__tflowGoogleMapsReady');

    script!.dispatchEvent(new Event('load'));
    let resolved = false;
    void promise.then(() => {
      resolved = true;
    });
    await Promise.resolve();
    expect(resolved).toBe(false);

    targetWindow.google = {
      maps: {
        importLibrary: async () => ({}),
      },
    };
    targetWindow.__tflowGoogleMapsReady?.();

    await expect(promise).resolves.toBeUndefined();
  });

  it('reuses one loader promise and one script for concurrent callers', () => {
    const first = loadGoogleMapsApi('test-browser-key', targetWindow, targetDocument);
    const second = loadGoogleMapsApi('test-browser-key', targetWindow, targetDocument);

    expect(second).toBe(first);
    expect(targetDocument.querySelectorAll('script[data-google-maps-loader]')).toHaveLength(1);
  });

  it('encodes the API key and preloads the configured vector map', () => {
    const url = new URL(createGoogleMapsScriptUrl('key with + symbols'));

    expect(url.origin).toBe('https://maps.googleapis.com');
    expect(url.searchParams.get('key')).toBe('key with + symbols');
    expect(url.searchParams.get('map_ids')).toBe('1b10a91fa2c97df36bad631b');
    expect(url.searchParams.get('loading')).toBe('async');
  });
});
