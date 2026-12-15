import { Component, type ReactNode } from "react";
import { recoverPage } from "../services/pageRecovery";

type Props = { children: ReactNode; canReload: boolean };

export default class PageBoundary extends Component<Props> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: Error) {
    if (this.props.canReload) {
      void recoverPage(error, () => this.props.canReload && this.state.failed && this.mounted);
    }
  }

  private mounted = true;
  componentDidMount() { this.mounted = true; }
  componentWillUnmount() { this.mounted = false; }

  render() {
    if (!this.state.failed) return this.props.children;
    return <section className="section-card" role="alert">
      <h2>Impossibile aprire questa pagina</h2>
      <p>Controlla la connessione o ricarica Cora per ottenere la versione aggiornata.</p>
      {!this.props.canReload && <p>Prima di ricaricare, salva le bozze e attendi la fine delle operazioni in corso.</p>}
      <button className="solid-button" onClick={() => location.reload()}>Ricarica Cora</button>
    </section>;
  }
}
