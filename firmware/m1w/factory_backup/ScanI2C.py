from machine import I2Ci2c = I2C(I2C.I2C0, freq=100000, scl=41, sda=40)
devices = i2c.scan()
print(devices)