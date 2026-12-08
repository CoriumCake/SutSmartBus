class Env {
  static const String connectionMode = 'tunnel';
  static const String apiUrl = 'https://bus-api.catcode.tech';
  static const String serverIp = 'localhost';
  static const int apiPort = 8000;
  // Pass the key at build time, never commit it:
  //   flutter run --dart-define=API_SECRET_KEY=...
  static const String apiSecretKey = String.fromEnvironment('API_SECRET_KEY');

  static bool get isTunnelMode => connectionMode == 'tunnel';
}
