/** This page's own address, secret included, to come back to after signing in. */
export function invitationPath(org: string, invitation: string, token: string): string {
  return `/invitations/${encodeURIComponent(org)}/${encodeURIComponent(invitation)}?token=${encodeURIComponent(token)}`;
}
