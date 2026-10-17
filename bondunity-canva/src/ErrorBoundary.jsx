import { Component } from 'react';

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }
  static getDerivedStateFromError(error) {
    return { error };
  }
  componentDidCatch(error, info) {
    console.error('BondUnity Canva crashed:', error, info);
  }
  clearSaveAndReload(fresh) {
    try {
      localStorage.removeItem('bucanva_save_v2');
      localStorage.removeItem('bucanva_save_v1');
    } catch { /* noop */ }
    window.location.hash = fresh ? '#new' : '';
    window.location.reload();
  }
  render() {
    if (!this.state.error) return this.props.children;
    const msg = String(this.state.error?.message || this.state.error);
    return (
      <div style={{
        height: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center',
        background: '#0d1117', color: '#e6edf3', fontFamily: 'system-ui, sans-serif',
      }}>
        <div style={{
          maxWidth: 480, width: '92%', background: '#161b22', border: '1px solid #30363d',
          borderRadius: 12, padding: 28, textAlign: 'center',
        }}>
          <div style={{ fontSize: 18, fontWeight: 800, marginBottom: 8 }}>BondUnity Canva hit a bug</div>
          <div style={{ fontSize: 13, color: '#8b949e', marginBottom: 8 }}>
            Your last autosave is untouched. Reload to resume, or start fresh.
          </div>
          <div style={{
            fontSize: 11, color: '#6e7681', fontFamily: 'monospace',
            background: '#0d1117', borderRadius: 6, padding: 8, marginBottom: 16,
            overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
          }}>{msg}</div>
          <div style={{ display: 'flex', gap: 8, justifyContent: 'center' }}>
            <button onClick={() => window.location.reload()} style={btnStyle(true)}>Reload</button>
            <button onClick={() => this.clearSaveAndReload(false)} style={btnStyle(false)}>Clear save + reload</button>
          </div>
        </div>
      </div>
    );
  }
}

function btnStyle(primary) {
  return {
    padding: '8px 14px', borderRadius: 8, cursor: 'pointer',
    border: '1px solid #30363d',
    background: primary ? '#2f81f7' : '#21262d', color: '#fff', fontSize: 13,
  };
}
