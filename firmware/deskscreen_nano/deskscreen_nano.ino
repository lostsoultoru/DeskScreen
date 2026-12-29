// DeskScreen: Arduino Nano как "мост" между ПК и экраном ILI9341.
// ПК рисует кадр и присылает только изменённые прямоугольники.
// Nano принимает байты по USB (1 000 000 бод) и сразу передаёт их в SPI.
//
// Подключение (резистор 1 кОм в разрыв каждой из 4 сигнальных линий экрана!):
//   D13 SCK -> SCK      D11 MOSI -> SDI(MOSI)
//   D10     -> CS       D9       -> DC
//   D8  -> 1-1.5 кОм -> RESET экрана (надёжнее). Или RESET прямо на 3V3: тогда сброс только командой.
//   D6  -> LED экрана, если на модуле у LED есть транзистор (ШИМ, яркость)
//   D3  -> «+» активного зуммера, «−» на GND
//   D2  <- I/O сенсорной кнопки TTP223 (питание кнопки 5V)
//   D4  <- переключатель KCD1 на GND: замкнут (I) = экран работает, разомкнут (O) = выключен
//
// Протокол (ПК -> Nano), числа little-endian:
//   A5 5A 01 x y w h  -> 'R', затем ПК шлёт w*h*2 байт RGB565 (старший байт первым) -> 'K'
//   A5 5A 02 f ms     -> гудок длиной ms (f не используется: зуммер активный) -> 'K'
//   A5 5A 03          -> проверка связи -> 'H'
//   A5 5A 04          -> событие кнопки: '0' нет, 'T' касание, 'D' двойное, 'L' долгое
//   A5 5A 05 v        -> яркость подсветки 0..255 -> 'K'
// После включения Nano сам присылает 'H', когда готов.

#include <SPI.h>

#define PIN_BUZ   3   // PD3
#define PIN_TOUCH 2   // PD2
#define PIN_BL    6   // PD6, ШИМ таймера 0
// ШИМ подсветки ~7,8 кГц вместо 980 Гц: на низкой яркости медленный ШИМ даёт бегущие полосы
// (биения с построчным обновлением матрицы). Таймер 0 после этого тикает в 8 раз быстрее,
// поэтому время в loop берём через MS(): millis() / 8.
#define FAST_PWM 1
#if FAST_PWM
static uint32_t msNow, msRaw;                  // настоящие миллисекунды, переполнение как у millis()
static uint32_t MS() {
  uint32_t d = millis() - msRaw;
  msNow += d >> 3; msRaw += d & ~7UL;
  return msNow;
}
#else
#define MS() millis()
#endif
#define PIN_SW    4   // PD4, переключатель на GND, внутренняя подтяжка

// 1 = переключатель установлен. 0 = его нет, экран всегда включён.
#define USE_SWITCH 1   // 0, если переключателя нет (иначе экран всегда тёмный)
#define PIN_RST   8
// D9 = PB1 (DC), D10 = PB2 (CS)

// Ориентация экрана. 0x28 = альбомная 320x240 (штырьки экрана слева). Перевёрнута на 180° -> 0xE8.
#define MADCTL_VAL 0x28

// Скорость SPI. 2 МГц хватает с запасом: узкое место всё равно USB (1 Мбод = 100 КБ/с),
// а с резисторами в линиях на 8 МГц экран может не стартовать. Не ставьте ниже 2 МГц:
// Nano перестанет успевать за USB.
#define SPI_HZ 2000000
// Скорость SPI для пикселей. Если появятся битые пиксели или полосы, поставьте 2000000.
#define SPI_DATA_HZ 8000000

// 1 = при включении 3 цветные полосы на 0,8 с: видно, что экран живой без ПК.
#define BOOT_TEST 0

// Кнопка: время в мс.
#define DEBOUNCE_ON   70  // касание засчитывается, если держится дольше: короткие наводки от экрана отсекаются
#define DEBOUNCE_OFF  30
#define STUCK_MS    4000  // дольше = залипание сенсора, не долгое касание
#define NOISE_EDGES    8  // столько переключений за 1 с = помеха, сенсор глушится на 2 с
#define LONG_MS     600   // дольше = долгое касание
#define DOUBLE_MS   280   // пауза, в которую можно коснуться второй раз

static inline void csLow()  { PORTB &= ~_BV(2); }
// CS всегда низкая: экран на шине один. Высокая CS через резистор подпитывала питание экрана 3,3 В,
// и на время передачи (CS низкая) яркость проседала: экран «моргал» при каждом обновлении.
#define CS_ALWAYS_LOW 1
static inline void csHigh() { if (!CS_ALWAYS_LOW) PORTB |= _BV(2); }
static inline void dcCmd()  { PORTB &= ~_BV(1); }
static inline void dcData() { PORTB |=  _BV(1); }

static inline void spiW(uint8_t b) {
  SPDR = b;
  while (!(SPSR & _BV(SPIF))) {}
}

static void writeCmd(uint8_t c) {
  dcCmd();
  spiW(c);
  dcData();
}

// Стандартная последовательность инициализации ILI9341.
// Формат: команда, число аргументов (бит 0x80 = после команды пауза), аргументы, [пауза мс].
static const uint8_t INIT_SEQ[] PROGMEM = {
  0xEF, 3, 0x03, 0x80, 0x02,
  0xCF, 3, 0x00, 0xC1, 0x30,
  0xED, 4, 0x64, 0x03, 0x12, 0x81,
  0xE8, 3, 0x85, 0x00, 0x78,
  0xCB, 5, 0x39, 0x2C, 0x00, 0x34, 0x02,
  0xF7, 1, 0x20,
  0xEA, 2, 0x00, 0x00,
  0xC0, 1, 0x23,
  0xC1, 1, 0x10,
  0xC5, 2, 0x3E, 0x28,
  0xC7, 1, 0x86,
  0x36, 1, MADCTL_VAL,
  0x37, 1, 0x00,
  0x3A, 1, 0x55,
  0xB1, 2, 0x00, 0x18,
  0xB6, 3, 0x08, 0x82, 0x27,
  0xF2, 1, 0x00,
  0x26, 1, 0x01,
  0xE0, 15, 0x0F, 0x31, 0x2B, 0x0C, 0x0E, 0x08, 0x4E, 0xF1, 0x37, 0x07, 0x10, 0x03, 0x0E, 0x09, 0x00,
  0xE1, 15, 0x00, 0x0E, 0x14, 0x03, 0x11, 0x07, 0x31, 0xC1, 0x48, 0x08, 0x0F, 0x0C, 0x31, 0x36, 0x0F,
  0x11, 0x80, 150,
  0x29, 0x80, 150,
  0x00
};

static void lcdInit() {
  // Аппаратный сброс через D8 (если RESET подключён к D8).
  pinMode(PIN_RST, OUTPUT);
  digitalWrite(PIN_RST, HIGH); delay(10);
  digitalWrite(PIN_RST, LOW);  delay(50);
  digitalWrite(PIN_RST, HIGH); delay(200);

  csLow();
  writeCmd(0x01);              // программный сброс
  csHigh();
  delay(150);

  const uint8_t *p = INIT_SEQ;
  uint8_t c;
  while ((c = pgm_read_byte(p++)) != 0x00) {
    uint8_t n = pgm_read_byte(p++);
    uint8_t argc = n & 0x7F;
    csLow();
    writeCmd(c);
    while (argc--) spiW(pgm_read_byte(p++));
    csHigh();
    if (n & 0x80) delay(pgm_read_byte(p++));
  }
}

// Устанавливает окно вывода и оставляет CS = LOW, DC = данные.
static void setWindow(uint16_t x0, uint16_t y0, uint16_t x1, uint16_t y1) {
  csLow();
  writeCmd(0x2A);
  spiW(x0 >> 8); spiW(x0); spiW(x1 >> 8); spiW(x1);
  writeCmd(0x2B);
  spiW(y0 >> 8); spiW(y0); spiW(y1 >> 8); spiW(y1);
  writeCmd(0x2C);
}

static void fillRect(uint16_t x, uint16_t y, uint16_t w, uint16_t h, uint16_t color) {
  setWindow(x, y, x + w - 1, y + h - 1);
  uint8_t hi = color >> 8, lo = color;
  for (uint32_t n = (uint32_t)w * h; n; n--) { spiW(hi); spiW(lo); }
  csHigh();
}

// ---------------------------------------------------------------- кнопка и зуммер
static bool     dispOn = true;              // положение переключателя
static uint8_t evq[8];
static uint8_t evHead = 0, evTail = 0;
static void pushEvent(uint8_t e) {
  if (!dispOn) return;                        // экран выключен: касания не считаем
  uint8_t n = (evHead + 1) & 7;
  if (n != evTail) { evq[evHead] = e; evHead = n; }   // очередь полна: событие теряется
}

static bool     rawLast = false, stable = false, longFired = false;
static uint8_t  taps = 0, edges = 0;
static uint32_t tWin = 0, muteUntil = 0;
static uint32_t tChange = 0, tDown = 0, tUp = 0;
static bool     buzOn = false;
static uint32_t buzOff = 0;
static uint8_t  blLevel = 0;                // яркость, которую просил ПК (0 до первой картинки)
static uint8_t  blCur = 0;                  // текущая яркость: плавно идёт к цели
static uint32_t blStep = 0;
static bool     swLast = true;
static uint32_t swChange = 0;

static inline bool switchOn() {
#if USE_SWITCH
  return !(PIND & _BV(4));                    // замкнут на GND = включено
#else
  return true;
#endif
}

// Вызывается, пока Nano ждёт байт от ПК. Работает быстрее 10 мкс: успевает между байтами UART.
static void service() {
  uint32_t now = MS();
  bool raw = PIND & _BV(2);
  if (raw != rawLast) {
    rawLast = raw; tChange = now;
    if (now - tWin >= 1000) { tWin = now; edges = 0; }
    if (++edges >= NOISE_EDGES) { muteUntil = now + 2000; taps = 0; longFired = true; }
  }
  if ((int32_t)(now - muteUntil) >= 0) {            // не в паузе после помехи
  if (stable && now - tDown >= STUCK_MS) { longFired = true; taps = 0; }   // залип: ждём отпускания
  if (raw != stable && now - tChange >= (raw ? DEBOUNCE_ON : DEBOUNCE_OFF)) {
    stable = raw;
    if (stable) { tDown = now; longFired = false; }
    else if (!longFired) { taps++; tUp = now; }
  }
  if (stable && !longFired && now - tDown >= LONG_MS) {
    pushEvent('L'); longFired = true; taps = 0;
  }
  if (!stable && taps && now - tUp >= DOUBLE_MS) {
    pushEvent(taps >= 3 ? 'P' : taps == 2 ? 'D' : 'T'); taps = 0;
  }
  }
  // плавное включение и гашение подсветки: 0 -> 255 примерно за 0,4 с
  uint8_t tgt = dispOn ? blLevel : 0;
  if (blCur != tgt && now - blStep >= 2) {
    blStep = now;
    int d = (int)tgt - blCur;
    int st = d / 8; if (st == 0) st = d > 0 ? 1 : -1;
    blCur += st;
    analogWrite(PIN_BL, blCur);
  }
  if (buzOn && (int32_t)(now - buzOff) >= 0) {
    PORTD &= ~_BV(3); buzOn = false;
  }
  // переключатель: антидребезг 30 мс
  bool sw = switchOn();
  if (sw != swLast) { swLast = sw; swChange = now; }
  if (sw != dispOn && now - swChange >= 30) {
    dispOn = sw;
    if (!dispOn) { PORTD &= ~_BV(3); buzOn = false; taps = 0; }
  }
}

// ---------------------------------------------------------------- UART
// Без библиотеки Serial: опрос регистров, чтобы успевать на 1 Мбод.
// Приём по прерыванию в кольцо 1,5 КБ: Nano рисует и одновременно принимает следующие байты.
#define RING 1536
static volatile uint8_t ring[RING];
static volatile uint16_t rHead = 0;
static uint16_t rTail = 0;
ISR(USART_RX_vect) {
  uint16_t h = rHead;
  ring[h] = UDR0;
  rHead = (h + 1 == RING) ? 0 : h + 1;
}
static inline uint16_t headNow() {
  uint8_t s = SREG; cli();
  uint16_t h = rHead;
  SREG = s;
  return h;
}
static void uartInit() {
  UCSR0A = _BV(U2X0);
  UBRR0  = 0;                                   // 16 МГц / (8 * 1) = 2 000 000 бод
  UCSR0C = _BV(UCSZ01) | _BV(UCSZ00);           // 8N1
  UCSR0B = _BV(RXEN0) | _BV(TXEN0) | _BV(RXCIE0);
}
static inline uint8_t rx() {
  while (headNow() == rTail) service();
  uint8_t b = ring[rTail];
  if (++rTail == RING) rTail = 0;
  return b;
}
static inline uint8_t rxFast() {               // внутри потока пикселей: кнопку опрашиваем, пока ждём байт
  while (headNow() == rTail) service();
  uint8_t b = ring[rTail];
  if (++rTail == RING) rTail = 0;
  return b;
}
static inline void tx(uint8_t b) {
  while (!(UCSR0A & _BV(UDRE0))) {}
  UDR0 = b;
}
static inline uint16_t rx16() {
  uint8_t lo = rx();
  uint8_t hi = rx();
  return (uint16_t)hi << 8 | lo;
}

void setup() {
  pinMode(PIN_BUZ, OUTPUT);
  digitalWrite(PIN_BUZ, LOW);
  pinMode(PIN_TOUCH, INPUT);
  pinMode(PIN_SW, INPUT_PULLUP);
  pinMode(PIN_BL, OUTPUT);
  analogWrite(PIN_BL, 0);                       // подсветка выключена, пока экран не очищен
  pinMode(9, OUTPUT);
  pinMode(10, OUTPUT);
  csHigh();
  SPI.begin();
  SPI.beginTransaction(SPISettings(SPI_HZ, MSBFIRST, SPI_MODE0));
  delay(100);                                   // питание экрана устанавливается
  lcdInit();
  lcdInit();                                    // второй раз: если первый пришёлся на нестабильное питание
  delay(5);
  dispOn = swLast = switchOn();
  analogWrite(PIN_BL, 0);                       // загорится плавно, когда ПК пришлёт яркость

#if BOOT_TEST
  fillRect(0,   0, 320, 80, 0xF800);            // красный
  fillRect(0,  80, 320, 80, 0x07E0);            // зелёный
  fillRect(0, 160, 320, 80, 0x001F);            // синий
  delay(800);
#endif
  fillRect(0, 0, 320, 240, 0x0000);             // чёрный до первого кадра от ПК
  SPI.endTransaction();                         // экран запущен: пиксели гоним быстрее
  SPI.beginTransaction(SPISettings(SPI_DATA_HZ, MSBFIRST, SPI_MODE0));

#if FAST_PWM
  TCCR0B = (TCCR0B & 0xF8) | 0x02;              // делитель 8: ШИМ на D5/D6 ~7,8 кГц
#endif
  uartInit();
  tx('H');
}

void loop() {
  if (rx() != 0xA5) return;
  if (rx() != 0x5A) return;
  uint8_t cmd = rx();

  if (cmd == 0x01) {
    uint16_t x = rx16(), y = rx16(), w = rx16(), h = rx16();
    if (w == 0 || h == 0 || (uint32_t)x + w > 320 || (uint32_t)y + h > 240) {
      tx('E');
      return;
    }
    setWindow(x, y, x + w - 1, y + h - 1);
    tx('R');
    uint32_t n = (uint32_t)w * h * 2;
    uint8_t got = 0;                            // 'A' на каждые 256 байт: ПК не переполнит кольцо
    while (n--) {
      uint8_t b = rxFast();
      if (++got == 0) { tx('A'); service(); }   // и каждые 256 байт: касание во время кадра не теряется
      while (!(SPSR & _BV(SPIF))) {}
      SPDR = b;
    }
    while (!(SPSR & _BV(SPIF))) {}
    csHigh();
    tx('K');
  } else if (cmd == 0x02) {
    rx16();                                     // частота: не нужна активному зуммеру
    uint16_t ms = rx16();
    if (ms && dispOn) {                         // выключен экран: зуммер молчит
      PORTD |= _BV(3); buzOn = true; buzOff = MS() + ms;
    } else {
      PORTD &= ~_BV(3); buzOn = false;
    }
    tx('K');
  } else if (cmd == 0x03) {
    tx('H');
  } else if (cmd == 0x04) {
    if (evHead == evTail) {
      tx('0');
    } else {
      tx(evq[evTail]);
      evTail = (evTail + 1) & 7;
    }
  } else if (cmd == 0x06) {
    // Сжатые пиксели, сплошной поток до w*h пикселей. Байт c < 128: повтор c+1 раз цвета (hi, lo).
    // c >= 128: дальше c-127 пикселей как есть. Каждые 256 прочитанных байт Nano шлёт 'A':
    // ПК держит в пути не больше 1,5 КБ, кольцо не переполняется.
    uint16_t x = rx16(), y = rx16(), w = rx16(), h = rx16();
    if (w == 0 || h == 0 || (uint32_t)x + w > 320 || (uint32_t)y + h > 240) {
      tx('E');
      return;
    }
    setWindow(x, y, x + w - 1, y + h - 1);
    tx('R');
    uint32_t left = (uint32_t)w * h;
    uint8_t got = 0;                            // счётчик байт до следующего 'A'
    #define RXC_(v) do { v = rxFast(); if (++got == 0) { tx('A'); service(); } } while (0)
    while (left) {
      uint8_t c; RXC_(c);
      if (c < 128) {
        uint8_t hi, lo; RXC_(hi); RXC_(lo);
        uint8_t n = c + 1;
        left -= n;
        while (n--) {
          while (!(SPSR & _BV(SPIF))) {} SPDR = hi;
          while (!(SPSR & _BV(SPIF))) {} SPDR = lo;
        }
      } else {
        uint8_t n = c - 127;
        left -= n;
        while (n--) {
          uint8_t hi, lo; RXC_(hi); RXC_(lo);
          while (!(SPSR & _BV(SPIF))) {} SPDR = hi;
          while (!(SPSR & _BV(SPIF))) {} SPDR = lo;
        }
      }
    }
    #undef RXC_
    while (!(SPSR & _BV(SPIF))) {}
    csHigh();
    tx('K');
  } else if (cmd == 0x05) {
    blLevel = rx();                             // подсветку плавно ведёт service()
    tx('K');
  }
}
