/** Error from the API that keeps the HTTP status (e.g. 401 wrong password, 503 catalog not built). */
export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}
