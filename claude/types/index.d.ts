export type Lage = {
  an: boolean;
  stimme: string;
  tempo: number;
  laut: number;
  laenge: number;
  hoehe: number;
  stimmen: string[];
  spricht: boolean;
};

export type LauschLage = {
  an: boolean;
  treffer?: number;
  letzter?: string;
  geraete?: Record<string, string>;
  pegel?: Record<string, Array<number | null>>;
};

declare module "claude-code" {
  interface PluginState {
    vorlesen: { lage: Shaped<Lage | null>; lausch: Shaped<LauschLage | null> };
  }
}
