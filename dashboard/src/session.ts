let token: string | undefined;

export function accessToken() {
  return token;
}

export function setAccessToken(value: string | undefined) {
  token = value;
}
