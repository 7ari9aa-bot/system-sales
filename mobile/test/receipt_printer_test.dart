import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:fihrist_mobile/core/printer/receipt_printer_service.dart';
import 'package:fihrist_mobile/data/models/product.dart';

void main() {
  group('ReceiptPrinterService', () {
    // Electronic tax invoicing is not activated: a printed receipt is a
    // plain sales receipt and must never claim fiscal approval — no
    // invented VAT number, no "approved e-invoice" line, no ZATCA QR.
    test('generateTextReceipt prints a plain sales receipt with no fiscal claim', () {
      final items = [
        CartItem(
          product: const Product(
            id: 'p1',
            name: 'قهوة عربي فاخرة',
            price: '35.00',
          ),
          quantity: 2,
        ),
      ];

      final receipt = ReceiptPrinterService.generateTextReceipt(
        storeName: 'متجر فهرست التجريبي',
        receiptNumber: 'REC-998877',
        timestamp: DateTime(2026, 11, 21, 10, 30),
        items: items,
        subtotal: '70.00',
        tax: '10.50',
        total: '80.50',
        paymentMethod: 'cash',
        cashierName: 'أحمد',
      );

      expect(receipt, contains('متجر فهرست التجريبي'));
      expect(receipt, contains('إيصال بيع'));
      expect(receipt, contains('REC-998877'));
      expect(receipt, contains('قهوة عربي فاخرة'));
      expect(receipt, contains('70.00 ر.س'));
      expect(receipt, contains('10.50 ر.س'));
      expect(receipt, contains('80.50 ر.س'));
      expect(receipt, contains('شكراً لزيارتكم ونسعد بخدمتكم'));

      // No invented fiscal identity or approval claim of any kind.
      expect(receipt, isNot(contains('ZATCA')));
      expect(receipt, isNot(contains('فاتورة إلكترونية معتمدة')));
      expect(receipt, isNot(contains('فاتورة ضريبية مبسطة')));
      expect(receipt, isNot(contains('الرقم الضريبي')));
      expect(receipt, isNot(contains('300123456700003')));
    });

    test('generateEscPosBytes returns a plain receipt with no ZATCA QR payload', () {
      final items = [
        CartItem(
          product: const Product(
            id: 'p1',
            name: 'تمر سكري',
            price: '65.00',
          ),
          quantity: 1,
        ),
      ];

      final bytes = ReceiptPrinterService.generateEscPosBytes(
        storeName: 'فهرست',
        receiptNumber: 'REC-1',
        timestamp: DateTime.now(),
        items: items,
        subtotal: '65.00',
        tax: '9.75',
        total: '74.75',
        paymentMethod: 'card',
      );

      expect(bytes.isNotEmpty, true);
      // ESC @ is [0x1B, 0x40]
      expect(bytes[0], 0x1B);
      expect(bytes[1], 0x40);

      final decoded = utf8.decode(bytes, allowMalformed: true);
      expect(decoded, contains('Sales Receipt'));
      expect(decoded, isNot(contains('Simplified Tax Invoice')));
      expect(decoded, isNot(contains('ZATCA')));
      expect(decoded, isNot(contains('300123456700003')));
      // No native ESC/POS QR print command (GS ( k ... fn 81) either.
      expect(
        bytes.join(','),
        isNot(contains([0x1D, 0x28, 0x6B].join(','))),
      );
    });
  });
}
