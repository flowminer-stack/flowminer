import api from './http';

export interface SystemCapabilities {
  /** The server has an SMTP host, so scheduled emails can go out. */
  email_configured: boolean;
}

export const system = {
  capabilities: async (): Promise<SystemCapabilities> => {
    const r = await api.get('/system/capabilities');
    return r.data;
  },
};
