import matplotlib.pyplot as plt
fig=plt.figure(figsize=(10,7))
plt.plot([0,1],[0,1])
plt.savefig('xrd.jpg',dpi=72)
plt.xlabel('2theta')
plt.legend(['a','b','c','d'])
